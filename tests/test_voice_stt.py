"""Mocked unit tests for Phase 03 microphone capture and faster-whisper STT."""

from __future__ import annotations

from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from rich.console import Console

from ravo.cli import run_chat_loop, run_devices_command, run_listen_command, run_mic_check_command
from ravo.core.config import RavoConfig, STTConfig
from ravo.core.interfaces import GenerationMetrics, StreamChunk, STTProvider, TranscriptionResult
from ravo.voice.microphone import (
    AudioCaptureError,
    list_input_devices,
    record_push_to_talk,
    resample_audio,
)
from ravo.voice.stt import FasterWhisperSTT, STTError, compute_rms


def test_resample_audio_downsamples_cleanly() -> None:
    src = np.sin(np.linspace(0, 2 * np.pi, 4800, endpoint=False)).astype(np.float32)
    dst = resample_audio(src, 48000, 16000)
    assert dst.dtype == np.float32
    assert dst.shape == (1600,)


def test_list_input_devices_filters_output_only() -> None:
    fake_devices = [
        {"name": "Built-in Mic", "max_input_channels": 2, "default_samplerate": 48000.0},
        {"name": "Speakers", "max_input_channels": 0, "default_samplerate": 48000.0},
    ]
    with (
        patch("ravo.voice.microphone.sd.query_devices", return_value=fake_devices),
        patch("ravo.voice.microphone.sd.default", SimpleNamespace(device=(0, 1))),
    ):
        devices = list_input_devices()

    assert len(devices) == 1
    assert devices[0].name == "Built-in Mic"
    assert devices[0].is_default is True


def test_list_input_devices_raises_on_portaudio_failure() -> None:
    with patch("ravo.voice.microphone.sd.query_devices", side_effect=RuntimeError("no audio")):
        with pytest.raises(AudioCaptureError, match="Failed to query"):
            list_input_devices()


def test_faster_whisper_stt_implements_protocol_and_skips_silence() -> None:
    mock_model = MagicMock()
    stt = FasterWhisperSTT(STTConfig(), model=mock_model)
    assert isinstance(stt, STTProvider)

    silent = np.zeros(16000, dtype=np.float32)
    assert compute_rms(silent) == 0.0
    result = stt.transcribe(silent, sample_rate=16000)

    assert result.is_silence is True
    assert result.text == ""
    mock_model.transcribe.assert_not_called()


def test_faster_whisper_stt_transcribes_speech_segments() -> None:
    mock_model = MagicMock()
    mock_model.transcribe.return_value = (
        [SimpleNamespace(text=" Hello "), SimpleNamespace(text="Ravo. ")],
        SimpleNamespace(language="en"),
    )
    stt = FasterWhisperSTT(STTConfig(), model=mock_model)
    audio = np.full(8000, 0.1, dtype=np.float32)

    result = stt.transcribe(audio, sample_rate=16000)

    assert result.is_silence is False
    assert result.text == "Hello Ravo."
    assert result.language == "en"
    assert result.duration_s == 0.5
    mock_model.transcribe.assert_called_once()


def test_faster_whisper_stt_raises_stt_error_on_failure() -> None:
    mock_model = MagicMock()
    mock_model.transcribe.side_effect = RuntimeError("decode crash")
    stt = FasterWhisperSTT(STTConfig(), model=mock_model)
    audio = np.full(8000, 0.1, dtype=np.float32)

    with pytest.raises(STTError, match="Speech transcription failed"):
        stt.transcribe(audio, sample_rate=16000)


def test_cli_devices_command_renders_table() -> None:
    fake_devices = [
        {"name": "USB Mic", "max_input_channels": 1, "default_samplerate": 16000.0},
    ]
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, no_color=True)
    with (
        patch("ravo.voice.microphone.sd.query_devices", return_value=fake_devices),
        patch("ravo.voice.microphone.sd.default", SimpleNamespace(device=(0, 0))),
    ):
        code = run_devices_command(console=console)

    assert code == 0
    assert "USB Mic" in buf.getvalue()


def test_cli_listen_command_transcribes_and_handles_silence() -> None:
    class FakeSTT:
        def __init__(self, text: str, is_silence: bool) -> None:
            self._res = TranscriptionResult(
                text=text, language="en", duration_s=1.0, inference_s=0.2, is_silence=is_silence
            )

        def transcribe(self, audio, *, sample_rate: int = 16000) -> TranscriptionResult:
            return self._res

    prompts = iter(["", ""])
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, no_color=True)
    code = run_listen_command(
        RavoConfig(),
        FakeSTT("Check system health", is_silence=False),
        console=console,
        input_fn=lambda _p: next(prompts),
        record_fn=lambda _cfg, _ev, device_index=None: np.full(16000, 0.1, dtype=np.float32),
    )
    assert code == 0
    assert "Check system health" in buf.getvalue()

    prompts_sil = iter(["", ""])
    buf_sil = StringIO()
    console_sil = Console(file=buf_sil, force_terminal=False, no_color=True)
    code_sil = run_listen_command(
        RavoConfig(),
        FakeSTT("", is_silence=True),
        console=console_sil,
        input_fn=lambda _p: next(prompts_sil),
        record_fn=lambda _cfg, _ev, device_index=None: np.zeros(16000, dtype=np.float32),
    )
    assert code_sil == 0
    assert "silence" in buf_sil.getvalue().lower()


def test_cli_listen_command_handles_audio_error() -> None:
    def _fail_record(_cfg, _ev, device_index=None):
        raise AudioCaptureError("Microphone disconnected")

    prompts = iter(["", ""])
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, no_color=True)
    code = run_listen_command(
        RavoConfig(),
        FasterWhisperSTT(STTConfig(), model=MagicMock()),
        console=console,
        input_fn=lambda _p: next(prompts),
        record_fn=_fail_record,
    )
    assert code == 1
    assert "Microphone disconnected" in buf.getvalue()


def test_record_push_to_talk_handles_permission_denied() -> None:
    from threading import Event

    fake_devices = [
        {"name": "Mic", "max_input_channels": 1, "default_samplerate": 16000.0},
    ]
    with (
        patch("ravo.voice.microphone.sd.query_devices", return_value=fake_devices),
        patch("ravo.voice.microphone.sd.default", SimpleNamespace(device=(0, 0))),
        patch("ravo.voice.microphone.sd.check_input_settings"),
        patch("ravo.voice.microphone.sd.InputStream", side_effect=PermissionError("denied")),
    ):
        with pytest.raises(AudioCaptureError, match="permission denied"):
            record_push_to_talk(STTConfig(), Event())


def test_cli_chat_voice_sends_transcript_to_llm() -> None:
    class FakeSTT:
        def transcribe(self, audio, *, sample_rate: int = 16000) -> TranscriptionResult:
            return TranscriptionResult(
                text="What is the capital of Japan?",
                language="en",
                duration_s=1.2,
                inference_s=0.3,
                is_silence=False,
            )

    class FakeLLM:
        def __init__(self) -> None:
            self.seen_messages: list[str] = []

        def list_models(self) -> list[str]:
            return ["qwen3:1.7b"]

        def chat(self, messages, *, model=None, cancel_event=None):
            return "Tokyo.", GenerationMetrics(model="qwen3:1.7b")

        def stream_chat(self, messages, *, model=None, cancel_event=None):
            self.seen_messages = [m.content for m in messages]
            yield StreamChunk(text="Tokyo.", done=False)
            yield StreamChunk(
                text="",
                done=True,
                metrics=GenerationMetrics(model="qwen3:1.7b", eval_count=2, total_duration_s=0.2),
            )

    # First "" triggers voice capture, second "" stops recording, "/exit" exits loop.
    inputs = iter(["", "", "/exit"])
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, no_color=True)
    llm = FakeLLM()

    code = run_chat_loop(
        RavoConfig(),
        llm,
        stt=FakeSTT(),
        console=console,
        input_fn=lambda _p: next(inputs),
        record_fn=lambda _cfg, _ev, device_index=None, level_callback=None: np.full(
            16000, 0.1, dtype=np.float32
        ),
    )

    assert code == 0
    assert "What is the capital of Japan?" in llm.seen_messages
    output = buf.getvalue()
    assert "Transcript: What is the capital of Japan?" in output
    assert "Tokyo." in output


def test_cli_mic_check_command_reports_metrics() -> None:
    class FakeSTT:
        def warmup(self) -> None:
            return None

        def transcribe(self, audio, *, sample_rate: int = 16000) -> TranscriptionResult:
            return TranscriptionResult(
                text="Testing one two",
                language="en",
                duration_s=2.0,
                inference_s=0.4,
                is_silence=False,
            )

    buf = StringIO()
    console = Console(file=buf, force_terminal=False, no_color=True)

    def _fake_record(cfg, ev, device_index=None, level_callback=None):
        if level_callback is not None:
            level_callback(0.1234)
        return np.full(32000, 0.1, dtype=np.float32)

    code = run_mic_check_command(
        RavoConfig(),
        FakeSTT(),
        seconds=2.0,
        console=console,
        record_fn=_fake_record,
    )

    assert code == 0
    output = buf.getvalue()
    assert "Microphone & STT Diagnostic" in output
    assert "Testing one two" in output
    assert "0.1234" in output
