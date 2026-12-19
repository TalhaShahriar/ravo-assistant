"""Mocked unit tests for Phase 04 local TTS, sanitization, and speech queue."""

from __future__ import annotations

from io import StringIO
from threading import Event
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from rich.console import Console

from ravo.cli import run_chat_loop, run_speak_command
from ravo.core.config import RavoConfig, TTSConfig
from ravo.core.interfaces import GenerationMetrics, StreamChunk, TranscriptionResult, TTSProvider
from ravo.voice.tts import (
    KokoroTTSProvider,
    SpeechSynthesizer,
    TTSError,
    sanitize_for_speech,
    split_sentences,
)


def test_sanitize_for_speech_strips_markdown_code_and_urls() -> None:
    raw = (
        "# Heading\n"
        "Check [Ravo docs](https://example.com) and **bold** `code`.\n"
        "```python\nprint('secret')\n```\n"
        "Visit https://github.com/TalhaShahriar/ravo-assistant for more."
    )
    cleaned = sanitize_for_speech(raw)
    assert "print" not in cleaned
    assert "Code block omitted." in cleaned
    assert "Ravo docs" in cleaned
    assert "https://" not in cleaned
    assert "link omitted" in cleaned
    assert "#" not in cleaned
    assert "**" not in cleaned


def test_split_sentences_splits_cleanly() -> None:
    parts = split_sentences("Hello Sir. Systems are nominal! Ready?")
    assert parts == ["Hello Sir.", "Systems are nominal!", "Ready?"]


def test_kokoro_tts_implements_protocol_and_missing_models_raise(tmp_path) -> None:
    cfg = TTSConfig(
        model_path=str(tmp_path / "missing.onnx"),
        voices_path=str(tmp_path / "missing.bin"),
    )
    provider = KokoroTTSProvider(cfg)
    assert isinstance(provider, TTSProvider)

    with pytest.raises(TTSError, match="Kokoro model files not found"):
        provider.speak("Hello.")


def test_kokoro_tts_synthesizes_and_plays_in_memory() -> None:
    fake_engine = MagicMock()
    fake_engine.get_voices.return_value = ["bm_george", "am_michael"]
    fake_engine.create.return_value = (np.ones(2400, dtype=np.float32) * 0.5, 24000)

    mock_stream = MagicMock()
    with patch("ravo.voice.tts.sd.OutputStream") as mock_out_cls:
        mock_out_cls.return_value.__enter__.return_value = mock_stream
        provider = KokoroTTSProvider(TTSConfig(voice="bm_george", volume=0.5), engine=fake_engine)
        provider.speak("Good morning.")

    fake_engine.create.assert_called_once_with(
        "Good morning.", voice="bm_george", speed=1.0, lang="en-gb"
    )
    assert mock_stream.write.called


def test_speech_synthesizer_falls_back_to_sapi_and_supports_stop() -> None:
    class FailingPrimary:
        def speak(self, text: str, *, cancel_event: Event | None = None) -> None:
            raise TTSError("kokoro unavailable")

        def stop(self) -> None:
            pass

    class RecordingFallback:
        def __init__(self) -> None:
            self.spoken: list[str] = []
            self.stopped = False

        def speak(self, text: str, *, cancel_event: Event | None = None) -> None:
            self.spoken.append(text)

        def stop(self) -> None:
            self.stopped = True

    fb = RecordingFallback()
    synth = SpeechSynthesizer(TTSConfig(), primary=FailingPrimary(), fallback=fb)
    try:
        sentences = synth.speak("First sentence. Second sentence.", wait=True)
        assert sentences == ["First sentence.", "Second sentence."]
        assert fb.spoken == ["First sentence.", "Second sentence."]

        synth.stop()
        assert fb.stopped is True
    finally:
        synth.close()


def test_speech_synthesizer_silent_fallback_when_all_providers_fail() -> None:
    class AlwaysFail:
        def speak(self, text: str, *, cancel_event: Event | None = None) -> None:
            raise TTSError("audio device missing")

        def stop(self) -> None:
            pass

    synth = SpeechSynthesizer(TTSConfig(), primary=AlwaysFail(), fallback=AlwaysFail())
    try:
        # Should not raise even when both primary and fallback fail.
        sentences = synth.speak("Fallback to text only.", wait=True)
        assert sentences == ["Fallback to text only."]
    finally:
        synth.close()


def test_cli_speak_and_full_voice_chat_pipeline() -> None:
    spoken_texts: list[str] = []

    class FakePrimary:
        def speak(self, text: str, *, cancel_event: Event | None = None) -> None:
            spoken_texts.append(text)

        def stop(self) -> None:
            pass

    synth = SpeechSynthesizer(TTSConfig(), primary=FakePrimary(), fallback=None)
    try:
        assert run_speak_command(RavoConfig(), "System ready.", tts=synth) == 0
        assert spoken_texts == ["System ready."]

        spoken_texts.clear()

        class FakeSTT:
            def transcribe(self, audio, *, sample_rate: int = 16000) -> TranscriptionResult:
                return TranscriptionResult(
                    text="How are you?",
                    language="en",
                    duration_s=1.0,
                    inference_s=0.1,
                    is_silence=False,
                )

        class FakeLLM:
            def list_models(self) -> list[str]:
                return ["qwen3:1.7b"]

            def chat(self, messages, *, model=None, cancel_event=None):
                return "All systems nominal.", GenerationMetrics(model="qwen3:1.7b")

            def stream_chat(self, messages, *, model=None, cancel_event=None):
                yield StreamChunk(text="All systems nominal. Ready to assist.", done=False)
                yield StreamChunk(
                    text="",
                    done=True,
                    metrics=GenerationMetrics(model="qwen3:1.7b", eval_count=6),
                )

        inputs = iter(["", "", "/exit"])
        buf = StringIO()
        console = Console(file=buf, force_terminal=False, no_color=True)
        code = run_chat_loop(
            RavoConfig(),
            FakeLLM(),
            stt=FakeSTT(),
            tts=synth,
            console=console,
            input_fn=lambda _p: next(inputs),
            record_fn=lambda _cfg, _ev, device_index=None, level_callback=None: np.full(
                16000, 0.1, dtype=np.float32
            ),
        )
        assert code == 0
        assert spoken_texts == ["All systems nominal.", "Ready to assist."]
    finally:
        synth.close()
