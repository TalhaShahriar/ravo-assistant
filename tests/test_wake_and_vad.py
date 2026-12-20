"""Mocked unit tests for Phase 07 state machine, Silero VAD, and openWakeWord detector."""

from __future__ import annotations

from io import StringIO
from unittest.mock import MagicMock

import numpy as np
import pytest
from rich.console import Console

from ravo.cli import run_wake_loop
from ravo.core.assistant import AssistantOrchestrator
from ravo.core.config import RavoConfig, WakeConfig
from ravo.core.interfaces import AssistantState, TranscriptionResult
from ravo.core.state import InvalidStateTransitionError, StateMachine
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import ToolRegistry
from ravo.tools.system import register_system_tools
from ravo.voice.tts import SpeechSynthesizer
from ravo.voice.vad import SilenceDetector, SileroVAD
from ravo.voice.wake_word import WakeWordDetector


def test_state_machine_valid_and_invalid_transitions() -> None:
    seen: list[tuple[AssistantState, AssistantState]] = []
    sm = StateMachine(on_change=lambda prev, nxt: seen.append((prev, nxt)))

    assert sm.state == AssistantState.IDLE
    sm.transition(AssistantState.LISTENING)
    sm.transition(AssistantState.TRANSCRIBING)
    sm.transition(AssistantState.THINKING)
    sm.transition(AssistantState.SPEAKING)
    sm.transition(AssistantState.FOLLOW_UP)
    sm.transition(AssistantState.IDLE)
    assert len(seen) == 6

    with pytest.raises(InvalidStateTransitionError):
        sm.transition(AssistantState.SPEAKING)


def test_silero_vad_and_silence_detector() -> None:
    mock_vad_model = MagicMock(return_value=np.array([[0.85]], dtype=np.float32))
    vad = SileroVAD(threshold=0.5, model=mock_vad_model)
    chunk = np.ones(512, dtype=np.float32) * 0.1
    assert vad.is_speech(chunk) is True

    det = SilenceDetector(silence_ms=800, chunk_ms=200.0, min_speech_chunks=2)
    # Silence before speech does not trigger end-of-speech
    assert det.update(False) is False
    assert det.speech_detected is False

    # Two speech chunks establish speech onset
    assert det.update(True) is False
    assert det.update(True) is False
    assert det.speech_detected is True

    # 4 * 200ms = 800ms trailing silence triggers utterance completion
    assert det.update(False) is False
    assert det.update(False) is False
    assert det.update(False) is False
    assert det.update(False) is True


def test_wake_word_detector_mute_cooldown_and_half_duplex() -> None:
    now = [10.0]
    mock_oww = MagicMock()
    mock_oww.predict.return_value = {"hey_ravo": 0.9}

    det = WakeWordDetector(
        WakeConfig(phrase="Hey Ravo", threshold=0.5, cooldown_seconds=2.0),
        model=mock_oww,
        clock_fn=lambda: now[0],
    )
    frame = np.ones(1280, dtype=np.float32) * 0.05

    # Triggers on first valid frame
    assert det.process_frame(frame) is True

    # Cooldown prevents immediate re-trigger
    now[0] = 10.5
    assert det.process_frame(frame) is False

    # After cooldown, triggers again
    now[0] = 13.0
    assert det.process_frame(frame) is True

    # Mute blocks detection
    now[0] = 16.0
    assert det.toggle_mute() is True
    assert det.process_frame(frame) is False
    assert det.toggle_mute() is False

    # Half-duplex speaking suppresses detection (no self-triggering)
    det.set_speaking(True)
    assert det.process_frame(frame) is False
    det.set_speaking(False)
    # Post-playback suppression window
    assert det.process_frame(frame) is False
    now[0] = 17.5
    assert det.process_frame(frame) is True

    # Calibration suggests safe threshold above ambient
    mock_oww.predict.return_value = {"hey_ravo": 0.42}
    suggested = det.calibrate_ambient([frame, frame])
    assert suggested == 0.57


def test_wake_loop_half_duplex_and_follow_up() -> None:
    cfg = RavoConfig(wake=WakeConfig(enabled=True, follow_up_seconds=5.0))
    registry = ToolRegistry()
    register_system_tools(registry, timezone="Asia/Dhaka")
    orchestrator = AssistantOrchestrator(cfg, MagicMock(), ToolExecutor(registry))

    class FakeSTT:
        def transcribe(self, audio, *, sample_rate: int = 16000) -> TranscriptionResult:
            return TranscriptionResult(
                text="What time is it?",
                language="en",
                duration_s=1.0,
                inference_s=0.1,
                is_silence=False,
            )

    speaking_states_during_tts: list[bool] = []
    det = WakeWordDetector(cfg.wake, model=MagicMock())

    class FakeTTSPrimary:
        def speak(self, text: str, *, cancel_event=None) -> None:
            speaking_states_during_tts.append(det.speaking)

        def stop(self) -> None:
            pass

    tts = SpeechSynthesizer(cfg.tts, primary=FakeTTSPrimary(), fallback=None)
    utterances = iter([np.full(16000, 0.1, dtype=np.float32), np.zeros(0, dtype=np.float32)])
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, no_color=True)

    try:
        code = run_wake_loop(
            cfg,
            orchestrator,
            FakeSTT(),
            detector=det,
            vad=SileroVAD(model=MagicMock()),
            tts=tts,
            console=console,
            max_cycles=2,
            listen_wake_fn=lambda _d, _ev: True,
            capture_utterance_fn=lambda *_a, **_kw: next(utterances),
        )
    finally:
        tts.close()

    assert code == 0
    assert speaking_states_during_tts == [True]
    assert det.speaking is False
    assert "The current time is" in buf.getvalue()


def test_wake_loop_exits_cleanly_on_wake_word_error() -> None:
    from ravo.voice.wake_word import WakeWordError

    cfg = RavoConfig()
    orchestrator = MagicMock()
    stt = MagicMock()
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, no_color=True)
    calls = 0

    def _boom(_det, _ev):
        nonlocal calls
        calls += 1
        raise WakeWordError("model missing")

    code = run_wake_loop(
        cfg,
        orchestrator,
        stt,
        detector=WakeWordDetector(cfg.wake, model=MagicMock()),
        vad=SileroVAD(model=MagicMock()),
        console=console,
        max_cycles=5,
        listen_wake_fn=_boom,
    )
    assert code == 1
    assert calls == 1
    assert "Wake error (stopping)" in buf.getvalue()
