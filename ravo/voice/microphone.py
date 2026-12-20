"""In-memory microphone capture and device enumeration for Ravo."""

from __future__ import annotations

import queue
import time
from collections.abc import Callable
from threading import Event
from typing import Any

import numpy as np
import sounddevice as sd

from ravo.core.config import STTConfig
from ravo.core.interfaces import AudioDeviceInfo


class AudioCaptureError(RuntimeError):
    """Raised when microphone enumeration or audio capture fails."""


def list_input_devices() -> list[AudioDeviceInfo]:
    """Return available audio input devices."""
    try:
        devices = sd.query_devices()
        default_in = sd.default.device[0] if sd.default.device is not None else -1
    except Exception as exc:
        raise AudioCaptureError(f"Failed to query audio devices: {exc}") from exc

    result: list[AudioDeviceInfo] = []
    for idx, dev in enumerate(devices):
        max_in = int(dev.get("max_input_channels", 0))
        if max_in > 0:
            result.append(
                AudioDeviceInfo(
                    index=idx,
                    name=str(dev.get("name", f"Device {idx}")),
                    max_input_channels=max_in,
                    default_samplerate=float(dev.get("default_samplerate", 16000.0)),
                    is_default=(idx == default_in),
                )
            )
    return result


def resample_audio(audio: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Linearly resample a 1D float32 audio array from `src_rate` to `dst_rate`."""
    if src_rate <= 0 or dst_rate <= 0:
        raise ValueError("Sample rates must be positive integers.")
    if audio.size == 0 or src_rate == dst_rate:
        return audio.astype(np.float32, copy=False)

    dst_len = max(1, int(round(audio.shape[0] * (dst_rate / src_rate))))
    src_x = np.linspace(0.0, 1.0, num=audio.shape[0], endpoint=False)
    dst_x = np.linspace(0.0, 1.0, num=dst_len, endpoint=False)
    return np.interp(dst_x, src_x, audio).astype(np.float32)


def _resolve_capture_rate(device_index: int | None, target_rate: int) -> int:
    """Return `target_rate` if supported, otherwise fall back to device default rate."""
    try:
        sd.check_input_settings(device=device_index, samplerate=target_rate, channels=1)
        return target_rate
    except Exception:
        dev_info = sd.query_devices(device=device_index, kind="input")
        fallback_rate = int(round(float(dev_info.get("default_samplerate", target_rate))))
        return fallback_rate if fallback_rate > 0 else target_rate


def record_push_to_talk(
    config: STTConfig,
    stop_event: Event,
    *,
    device_index: int | None = None,
    level_callback: Callable[[float], None] | None = None,
) -> np.ndarray:
    """Record mono float32 audio in memory until `stop_event` or max duration."""
    selected_device = device_index if device_index is not None else config.device_index
    try:
        input_devices = list_input_devices()
    except AudioCaptureError:
        raise
    if not input_devices:
        raise AudioCaptureError("No audio input (microphone) devices found.")

    try:
        capture_rate = _resolve_capture_rate(selected_device, config.sample_rate)
    except Exception as exc:
        raise AudioCaptureError(f"Selected microphone is unavailable: {exc}") from exc

    frames: list[np.ndarray] = []

    def _callback(indata: np.ndarray, _frames: int, _time_info: Any, status: Any) -> None:
        if status:
            # Drop/overflow flags are non-fatal; keep capturing available frames.
            pass
        mono = indata[:, 0].copy()
        frames.append(mono)
        if level_callback is not None and mono.size > 0:
            rms = float(np.sqrt(np.mean(np.square(mono))))
            level_callback(rms)

    deadline = time.monotonic() + config.max_recording_seconds
    try:
        with sd.InputStream(
            samplerate=capture_rate,
            channels=1,
            dtype="float32",
            device=selected_device,
            callback=_callback,
        ):
            while not stop_event.is_set() and time.monotonic() < deadline:
                time.sleep(0.05)
    except PermissionError as exc:
        raise AudioCaptureError(f"Microphone permission denied: {exc}") from exc
    except Exception as exc:
        msg = str(exc)
        if "permission" in msg.lower() or "access" in msg.lower():
            raise AudioCaptureError(f"Microphone permission denied: {msg}") from exc
        raise AudioCaptureError(f"Microphone recording failed: {msg}") from exc

    if not frames:
        return np.zeros(0, dtype=np.float32)

    audio = np.concatenate(frames).astype(np.float32, copy=False)
    if capture_rate != config.sample_rate:
        audio = resample_audio(audio, capture_rate, config.sample_rate)
    return audio


def record_vad_utterance(
    config: STTConfig,
    vad: Any,
    silence_detector: Any,
    stop_event: Event,
    *,
    device_index: int | None = None,
    no_speech_timeout_s: float | None = None,
    pre_roll: np.ndarray | None = None,
) -> np.ndarray:
    """Record 16 kHz mono audio until VAD detects trailing silence after speech."""
    selected_device = device_index if device_index is not None else config.device_index
    input_devices = list_input_devices()
    if not input_devices:
        raise AudioCaptureError("No audio input (microphone) devices found.")

    capture_rate = _resolve_capture_rate(selected_device, config.sample_rate)
    chunk_samples = max(512, int(round(capture_rate * 0.032)))  # 32 ms chunks
    frames: list[np.ndarray] = []
    chunk_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=256)
    silence_detector.reset()

    def _callback(indata: np.ndarray, _frames: int, _time_info: Any, _status: Any) -> None:
        # Keep PortAudio real-time callback lightweight: enqueue raw samples only.
        try:
            chunk_queue.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    start_t = time.monotonic()
    deadline = start_t + config.max_recording_seconds
    try:
        with sd.InputStream(
            samplerate=capture_rate,
            channels=1,
            dtype="float32",
            blocksize=chunk_samples,
            device=selected_device,
            callback=_callback,
        ):
            while not stop_event.is_set() and time.monotonic() < deadline:
                try:
                    mono = chunk_queue.get(timeout=0.05)
                except queue.Empty:
                    if (
                        no_speech_timeout_s is not None
                        and not silence_detector.speech_detected
                        and (time.monotonic() - start_t) >= no_speech_timeout_s
                    ):
                        break
                    continue
                frames.append(mono)
                resamp = (
                    resample_audio(mono, capture_rate, config.sample_rate)
                    if capture_rate != config.sample_rate
                    else mono
                )
                if silence_detector.update(bool(vad.is_speech(resamp))):
                    stop_event.set()
                    break
                if (
                    no_speech_timeout_s is not None
                    and not silence_detector.speech_detected
                    and (time.monotonic() - start_t) >= no_speech_timeout_s
                ):
                    break
    except PermissionError as exc:
        raise AudioCaptureError(f"Microphone permission denied: {exc}") from exc
    except Exception as exc:
        raise AudioCaptureError(f"VAD recording failed: {exc}") from exc

    if not frames or not silence_detector.speech_detected:
        return np.zeros(0, dtype=np.float32)

    audio = np.concatenate(frames).astype(np.float32, copy=False)
    if capture_rate != config.sample_rate:
        audio = resample_audio(audio, capture_rate, config.sample_rate)
    if pre_roll is not None and pre_roll.size > 0:
        audio = np.concatenate([pre_roll.astype(np.float32, copy=False), audio])
    return audio
