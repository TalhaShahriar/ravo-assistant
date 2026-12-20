"""Opt-in openWakeWord ONNX detector with mute and half-duplex anti-self-triggering."""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from ravo.core.config import WakeConfig


class WakeWordError(RuntimeError):
    """Raised when wake-word model initialization or detection fails."""


class WakeWordDetector:
    """Detects wake phrase in 16 kHz audio frames with mute and speaking suppression."""

    def __init__(
        self,
        config: WakeConfig,
        *,
        model: Any | None = None,
        clock_fn: Any = time.monotonic,
    ) -> None:
        self.config = config
        self._model = model
        self._clock = clock_fn
        self._muted = False
        self._speaking = False
        self._suppress_until = 0.0
        self._last_trigger = -1e9

    @property
    def muted(self) -> bool:
        """Whether wake-word detection is currently muted."""
        return self._muted

    @property
    def speaking(self) -> bool:
        """Whether Ravo is currently speaking (half-duplex suppression)."""
        return self._speaking

    def mute(self) -> None:
        """Mute wake-word detection."""
        self._muted = True

    def unmute(self) -> None:
        """Unmute wake-word detection."""
        self._muted = False

    def toggle_mute(self) -> bool:
        """Toggle mute state and return the new muted status."""
        self._muted = not self._muted
        return self._muted

    def set_speaking(self, active: bool) -> None:
        """Set half-duplex speaking state to prevent self-triggering on TTS playback."""
        self._speaking = active
        if not active:
            # Brief post-playback cooldown avoids catching speaker tail/echo.
            self._suppress_until = self._clock() + min(0.8, self.config.cooldown_seconds)
            if self._model is not None and hasattr(self._model, "reset"):
                self._model.reset()

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from openwakeword.model import Model

            models = [self.config.model_path] if self.config.model_path else ["hey_jarvis"]
            self._model = Model(wakeword_models=models, inference_framework="onnx")
        except Exception as exc:
            raise WakeWordError(
                f"Failed to load openWakeWord ONNX model: {exc}. "
                "Download models with: python -c \"import openwakeword.utils; "
                "openwakeword.utils.download_models(['hey_jarvis'])\""
            ) from exc
        return self._model

    def process_frame(self, frame_f32: np.ndarray) -> bool:
        """Process one 16 kHz mono float32 frame; returns True if wake phrase triggered."""
        if self._muted or self._speaking:
            return False

        now = self._clock()
        if now < self._suppress_until:
            return False
        if (now - self._last_trigger) < self.config.cooldown_seconds:
            return False

        arr = np.asarray(frame_f32, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return False

        # openWakeWord expects 16-bit PCM int16 samples at 16 kHz.
        pcm16 = np.clip(arr * 32767.0, -32768.0, 32767.0).astype(np.int16)
        model = self._get_model()
        scores = model.predict(pcm16)
        if not isinstance(scores, dict) or not scores:
            return False

        max_score = max(float(v) for v in scores.values())
        if max_score >= self.config.threshold:
            self._last_trigger = now
            if hasattr(model, "reset"):
                model.reset()
            return True
        return False

    def calibrate_ambient(self, frames: list[np.ndarray]) -> float:
        """Measure peak ambient wake score across idle frames and return a safe threshold."""
        if not frames:
            return self.config.threshold
        model = self._get_model()
        peak = 0.0
        for frame in frames:
            arr = np.asarray(frame, dtype=np.float32).reshape(-1)
            if arr.size == 0:
                continue
            pcm16 = np.clip(arr * 32767.0, -32768.0, 32767.0).astype(np.int16)
            scores = model.predict(pcm16)
            if isinstance(scores, dict) and scores:
                peak = max(peak, *(float(v) for v in scores.values()))
        return round(min(0.95, max(self.config.threshold, peak + 0.15)), 2)
