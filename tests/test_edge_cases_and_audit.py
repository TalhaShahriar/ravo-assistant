"""Targeted edge-case, boundary, error-handling, and concurrency tests."""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from pydantic import ValidationError

from ravo.cli import build_parser, main
from ravo.core.config import LLMConfig, load_config
from ravo.core.events import AppEvent
from ravo.core.router import IntentRouter
from ravo.memory.database import MemoryDatabase
from ravo.memory.retrieval import MemoryManager
from ravo.security.audit import AuditLogger
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import EmptyToolArgs, ToolDefinition, ToolRegistry
from ravo.tools.system import register_system_tools
from ravo.voice.microphone import record_vad_utterance, resample_audio
from ravo.voice.vad import SilenceDetector


def test_config_empty_yaml_and_bounds_validation(tmp_path: Path, monkeypatch) -> None:
    empty_cfg = tmp_path / "empty.yaml"
    empty_cfg.write_text("", encoding="utf-8")
    loaded = load_config(empty_cfg)
    assert loaded.assistant.name == "Ravo"

    with pytest.raises(ValidationError):
        LLMConfig(num_ctx=64)  # below ge=512
    with pytest.raises(ValidationError):
        LLMConfig(temperature=5.0)  # above le=2.0

    # Frozen mode checks RAVO_DATA_DIR/config.yaml
    frozen_cfg = tmp_path / "config.yaml"
    frozen_cfg.write_text("assistant:\n  name: RavoFrozen\n", encoding="utf-8")
    monkeypatch.setenv("RAVO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert load_config(None).assistant.name == "RavoFrozen"


def test_cli_parser_and_app_event_model(capsys) -> None:
    parser = build_parser()
    args = parser.parse_args(["health", "--no-ollama", "--json"])
    assert args.command == "health"
    assert args.no_ollama is True
    assert args.json is True

    exit_code = main(["health", "--no-ollama", "--json"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True

    evt = AppEvent(kind="reminder_due", payload={"id": 1})
    assert evt.kind == "reminder_due"
    assert evt.payload == {"id": 1}
    assert evt.timestamp


def test_router_boundary_inputs() -> None:
    reg = ToolRegistry()
    register_system_tools(reg)
    executor = ToolExecutor(reg)
    try:
        router = IntentRouter(executor)
        assert router.match("") is None
        assert router.match("   ") is None
        assert router.match("a" * 121) is None  # > 120 char boundary
        assert router.match("set volume to 999") == ("set_volume", {"level": 100})
        assert router.match("volume 0") == ("set_volume", {"level": 0})
        assert router.match("tell me a joke about cats") is None
    finally:
        executor.close()


def test_memory_invalid_inputs_and_concurrent_thread_safety(tmp_path: Path) -> None:
    db = MemoryDatabase(tmp_path / "concurrent.db")
    mgr = MemoryManager(db)
    try:
        with pytest.raises(ValueError):
            mgr.remember("   ")
        assert mgr.update(99999, "missing") is None
        assert mgr.forget(memory_id=None, query=None) == 0

        errors: list[Exception] = []

        def _worker(worker_id: int) -> None:
            try:
                for i in range(10):
                    mgr.remember(f"fact-{worker_id}-{i}", category="stress")
                    db.record_tool_history("stress_tool", True, 0.001)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_worker, args=(w,)) for w in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        assert errors == []
        entries = mgr.list_recent(limit=100)
        assert len(entries) == 40
        count = db.conn.execute("SELECT COUNT(*) FROM tool_history").fetchone()[0]
        assert int(count) == 40
    finally:
        db.close()


def test_audit_logger_writes_redacted_jsonl_and_history_error_is_isolated(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "audit.jsonl"
    audit = AuditLogger(log_path)

    def _bad_history(_name: str, _ok: bool, _dur: float) -> None:
        raise RuntimeError("history db offline")

    reg = ToolRegistry()
    reg.register(
        ToolDefinition(
            name="ping",
            description="Ping tool",
            args_schema=EmptyToolArgs,
            handler=lambda _a: {"pong": True},
        )
    )
    executor = ToolExecutor(reg, audit=audit, history_recorder=_bad_history)
    try:
        res = executor.execute("ping", {})
        assert res.ok is True
    finally:
        executor.close()

    audit.record(
        tool_name="login",
        args={"api_key": "supersecret123", "user": "alice"},
        allowed=True,
        ok=True,
        duration_s=0.01,
    )
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    entry = json.loads(lines[1])
    assert entry["args"]["api_key"] == "[REDACTED]"
    assert entry["args"]["user"] == "alice"


def test_resample_audio_invalid_and_empty_inputs() -> None:
    with pytest.raises(ValueError):
        resample_audio(np.zeros(10, dtype=np.float32), 0, 16000)
    with pytest.raises(ValueError):
        resample_audio(np.zeros(10, dtype=np.float32), 16000, -1)
    empty = resample_audio(np.zeros(0, dtype=np.float32), 48000, 16000)
    assert empty.size == 0


def test_record_vad_utterance_consumes_queued_chunks_and_stops_on_silence() -> None:
    from ravo.core.config import STTConfig

    class FakeVAD:
        def __init__(self) -> None:
            # 3 speech frames followed by silence frames
            self._seq = iter([True, True, True] + [False] * 40)

        def is_speech(self, _chunk: np.ndarray) -> bool:
            return next(self._seq, False)

    class FakeStream:
        def __init__(self, *, callback, **_kwargs) -> None:
            self._cb = callback

        def __enter__(self):
            chunk = np.full((512, 1), 0.1, dtype=np.float32)
            for _ in range(35):
                self._cb(chunk, 512, None, None)
            return self

        def __exit__(self, *_exc) -> None:
            pass

    cfg = STTConfig(sample_rate=16000, max_recording_seconds=3.0)
    det = SilenceDetector(silence_ms=128, chunk_ms=32.0, min_speech_chunks=2)
    stop_ev = threading.Event()
    fake_dev = [{"name": "Mic", "max_input_channels": 1, "default_samplerate": 16000.0}]

    with (
        patch("ravo.voice.microphone.list_input_devices", return_value=[MagicMock()]),
        patch("ravo.voice.microphone.sd.check_input_settings"),
        patch("ravo.voice.microphone.sd.query_devices", return_value=fake_dev[0]),
        patch("ravo.voice.microphone.sd.InputStream", FakeStream),
    ):
        audio = record_vad_utterance(cfg, FakeVAD(), det, stop_ev)

    assert audio.size > 0
    assert det.speech_detected is True
    assert stop_ev.is_set() is True


def test_tool_executor_rejects_non_dict_args_and_handles_exception() -> None:
    reg = ToolRegistry()
    reg.register(
        ToolDefinition(
            name="explode",
            description="Always fails",
            args_schema=EmptyToolArgs,
            handler=lambda _a: (_ for _ in ()).throw(RuntimeError("boom")),
        )
    )
    executor = ToolExecutor(reg)
    try:
        bad = executor.execute("explode", "not-a-dict")
        assert bad.ok is False
        assert "expected object" in (bad.error or "")

        boom = executor.execute("explode", {})
        assert boom.ok is False
        assert "boom" in (boom.error or "")
    finally:
        executor.close()
