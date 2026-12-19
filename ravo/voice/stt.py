"""Local speech-to-text provider using faster-whisper on CPU INT8."""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from faster_whisper import WhisperModel

from ravo.core.config import STTConfig
from ravo.core.interfaces import TranscriptionResult


class STTError(RuntimeError):
    """Raised when speech-to-text initialization or transcription fails."""


def compute_rms(audio: np.ndarray) -> float:
    """Compute root-mean-square amplitude of a 1D float32 audio signal."""
    if audio.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio.astype(np.float32, copy=False)))))


class FasterWhisperSTT:
    """CPU-first local Whisper STT provider implementing `STTProvider`."""

    def __init__(self, config: STTConfig, model: Any | None = None) -> None:
        self.config = config
        self._model = model

    def _get_model(self) -> Any:
        if self._model is None:
            try:
                self._model = WhisperModel(
                    self.config.model,
                    device=self.config.device,
                    compute_type=self.config.compute_type,
                    cpu_threads=self.config.cpu_threads,
                    num_workers=self.config.num_workers,
                )
            except Exception as exc:
                raise STTError(
                    f"Failed to load Whisper model {self.config.model!r}: {exc}"
                ) from exc
        return self._model

    def warmup(self) -> None:
        """Eagerly load the Whisper model into memory."""
        self._get_model()

    def transcribe(
        self,
        audio: np.ndarray,
        *,
        sample_rate: int = 16000,
    ) -> TranscriptionResult:
        """Transcribe mono float32 audio into text, skipping pure silence."""
        arr = np.asarray(audio, dtype=np.float32).reshape(-1)
        duration_s = round(arr.size / float(sample_rate), 3) if sample_rate > 0 else 0.0

        if arr.size == 0 or compute_rms(arr) < self.config.silence_rms_threshold:
            return TranscriptionResult(
                text="",
                language=self.config.language,
                duration_s=duration_s,
                inference_s=0.0,
                is_silence=True,
            )

        model = self._get_model()
        start = time.perf_counter()
        try:
            segments, info = model.transcribe(
                arr,
                language=self.config.language,
                beam_size=self.config.beam_size,
                vad_filter=False,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
        except Exception as exc:
            raise STTError(f"Speech transcription failed: {exc}") from exc

        inference_s = round(time.perf_counter() - start, 3)
        detected_lang = getattr(info, "language", None) or self.config.language
        return TranscriptionResult(
            text=text,
            language=detected_lang,
            duration_s=duration_s,
            inference_s=inference_s,
            is_silence=(text == ""),
        )
