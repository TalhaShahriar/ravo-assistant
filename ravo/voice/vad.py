"""Silero ONNX Voice Activity Detection (VAD) and silence end-of-speech tracker."""

from __future__ import annotations

from typing import Any

import numpy as np


class VADError(RuntimeError):
    """Raised when VAD initialization or inference fails."""


class SileroVAD:
    """CPU-only Silero ONNX VAD wrapper using faster-whisper's bundled ONNX model."""

    CHUNK_SAMPLES = 512  # 32 ms at 16 kHz

    def __init__(self, *, threshold: float = 0.5, model: Any | None = None) -> None:
        self.threshold = threshold
        self._model = model

    def _get_model(self) -> Any:
        if self._model is None:
            try:
                from faster_whisper.vad import get_vad_model

                self._model = get_vad_model()
            except Exception as exc:
                raise VADError(f"Failed to load Silero VAD ONNX model: {exc}") from exc
        return self._model

    def speech_probability(self, audio_chunk: np.ndarray) -> float:
        """Return max speech probability for a 1D float32 16 kHz audio chunk."""
        arr = np.asarray(audio_chunk, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return 0.0
        rem = arr.size % self.CHUNK_SAMPLES
        if rem != 0:
            arr = np.pad(arr, (0, self.CHUNK_SAMPLES - rem))
        model = self._get_model()
        probs = np.asarray(model(arr, num_samples=self.CHUNK_SAMPLES), dtype=np.float32)
        return float(np.max(probs)) if probs.size > 0 else 0.0

    def is_speech(self, audio_chunk: np.ndarray) -> bool:
        """Return True if speech probability meets or exceeds `threshold`."""
        return self.speech_probability(audio_chunk) >= self.threshold


class SilenceDetector:
    """Tracks speech onset and trailing silence duration for automatic utterance stop."""

    def __init__(
        self,
        *,
        silence_ms: int = 800,
        chunk_ms: float = 32.0,
        min_speech_chunks: int = 2,
    ) -> None:
        self.silence_ms = silence_ms
        self.chunk_ms = chunk_ms
        self.min_speech_chunks = min_speech_chunks
        self._speech_chunks = 0
        self._trailing_silence_ms = 0.0

    @property
    def speech_detected(self) -> bool:
        """True once at least `min_speech_chunks` of speech have been observed."""
        return self._speech_chunks >= self.min_speech_chunks

    def update(self, is_speech: bool) -> bool:
        """Update with one frame's VAD result; returns True when utterance is complete."""
        if is_speech:
            self._speech_chunks += 1
            self._trailing_silence_ms = 0.0
            return False

        if self.speech_detected:
            self._trailing_silence_ms += self.chunk_ms
            if self._trailing_silence_ms >= self.silence_ms:
                return True
        return False

    def reset(self) -> None:
        """Reset state for the next utterance."""
        self._speech_chunks = 0
        self._trailing_silence_ms = 0.0
