"""Local text-to-speech providers, text sanitization, and bounded speech queue."""

from __future__ import annotations

import logging
import queue
import re
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

import numpy as np
import sounddevice as sd

from ravo.core.config import TTSConfig
from ravo.core.interfaces import TTSProvider

_log = logging.getLogger(__name__)

_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")
_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_MD_BULLET_RE = re.compile(r"^\s*[-*+]\s+", re.MULTILINE)
_MD_EMPHASIS_RE = re.compile(r"[*_~]{1,3}")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


class TTSError(RuntimeError):
    """Raised when local speech synthesis or playback fails."""


def sanitize_for_speech(text: str) -> str:
    """Strip markdown, code blocks, and raw URLs so spoken output stays natural."""
    cleaned = _CODE_BLOCK_RE.sub(" Code block omitted. ", text)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub("link omitted", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _MD_HEADING_RE.sub("", cleaned)
    cleaned = _MD_BULLET_RE.sub("", cleaned)
    cleaned = _MD_EMPHASIS_RE.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def split_sentences(text: str) -> list[str]:
    """Split sanitized text into non-empty sentence chunks."""
    sanitized = sanitize_for_speech(text)
    if not sanitized:
        return []
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(sanitized)]
    return [p for p in parts if p]


def _infer_kokoro_lang(voice: str, configured_lang: str) -> str:
    if voice.startswith("a"):
        return "en-us"
    if voice.startswith("b"):
        return "en-gb"
    return configured_lang


class KokoroTTSProvider:
    """Primary local TTS provider using Kokoro-ONNX and in-memory audio playback."""

    def __init__(self, config: TTSConfig, engine: Any | None = None) -> None:
        self.config = config
        self._engine = engine
        self._lock = Lock()
        self._active_cancel: Event | None = None

    def _get_engine(self) -> Any:
        if self._engine is not None:
            return self._engine

        model_path = Path(self.config.model_path)
        voices_path = Path(self.config.voices_path)
        if not model_path.exists() or not voices_path.exists():
            raise TTSError(
                f"Kokoro model files not found ({model_path}, {voices_path}). "
                "Run `python scripts/setup_kokoro_models.py` to download them."
            )

        try:
            from kokoro_onnx import Kokoro

            self._engine = Kokoro(str(model_path), str(voices_path))
        except Exception as exc:
            raise TTSError(f"Failed to initialize Kokoro-ONNX: {exc}") from exc
        return self._engine

    def _resolve_voice(self, engine: Any) -> str:
        try:
            available = list(engine.get_voices())
        except Exception:
            return self.config.voice
        if not available or self.config.voice in available:
            return self.config.voice
        for v in available:
            if v.startswith("bm_"):
                return v
        return available[0]

    def speak(self, text: str, *, cancel_event: Event | None = None) -> None:
        """Synthesize `text` into memory and play it via sounddevice."""
        if not text.strip():
            return
        if cancel_event is not None and cancel_event.is_set():
            return

        engine = self._get_engine()
        voice = self._resolve_voice(engine)
        lang = _infer_kokoro_lang(voice, self.config.lang)

        try:
            samples, sample_rate = engine.create(
                text,
                voice=voice,
                speed=self.config.speed,
                lang=lang,
            )
        except Exception as exc:
            raise TTSError(f"Kokoro synthesis failed: {exc}") from exc

        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return
        if self.config.volume != 1.0:
            arr = np.clip(arr * self.config.volume, -1.0, 1.0).astype(np.float32)

        self._active_cancel = cancel_event
        try:
            self._play_array(arr, int(sample_rate), cancel_event)
        finally:
            self._active_cancel = None

    def _play_array(
        self,
        samples: np.ndarray,
        sample_rate: int,
        cancel_event: Event | None,
    ) -> None:
        chunk_size = max(512, sample_rate // 20)  # ~50 ms chunks for responsive stop()
        try:
            with sd.OutputStream(samplerate=sample_rate, channels=1, dtype="float32") as stream:
                for start in range(0, samples.shape[0], chunk_size):
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    chunk = samples[start : start + chunk_size].reshape(-1, 1)
                    stream.write(chunk)
        except Exception as exc:
            raise TTSError(f"Audio playback failed: {exc}") from exc

    def stop(self) -> None:
        """Signal any active playback to stop immediately."""
        if self._active_cancel is not None:
            self._active_cancel.set()
        try:
            sd.stop()
        except Exception:
            pass


class SapiTTSProvider:
    """Offline Windows SAPI fallback TTS provider via pyttsx3."""

    def __init__(self, config: TTSConfig) -> None:
        self.config = config
        self._lock = Lock()
        self._engine_lock = Lock()
        self._engine: Any | None = None

    def speak(self, text: str, *, cancel_event: Event | None = None) -> None:
        """Speak `text` synchronously using Windows SAPI with per-thread COM init."""
        if not text.strip():
            return
        if cancel_event is not None and cancel_event.is_set():
            return

        with self._lock:
            com_initialized = False
            try:
                try:
                    import comtypes

                    comtypes.CoInitialize()
                    com_initialized = True
                except ImportError:
                    pass
                import pyttsx3

                engine = pyttsx3.init()
                with self._engine_lock:
                    self._engine = engine
                engine.setProperty("rate", int(175 * self.config.speed))
                engine.setProperty("volume", max(0.0, min(1.0, self.config.volume)))
                engine.say(text)
                engine.runAndWait()
            except Exception as exc:
                raise TTSError(f"Windows SAPI TTS failed: {exc}") from exc
            finally:
                with self._engine_lock:
                    self._engine = None
                if com_initialized:
                    try:
                        import comtypes

                        comtypes.CoUninitialize()
                    except Exception:
                        pass

    def stop(self) -> None:
        """Stop active SAPI playback if running."""
        with self._engine_lock:
            engine = self._engine
        if engine is not None:
            try:
                engine.stop()
            except Exception as exc:
                _log.debug("Ignoring error stopping SAPI TTS: %s", exc)


class SpeechSynthesizer:
    """Bounded, cancellable sentence-by-sentence speech queue with fallback."""

    def __init__(
        self,
        config: TTSConfig,
        *,
        primary: TTSProvider | None = None,
        fallback: TTSProvider | None = None,
    ) -> None:
        self.config = config
        self._primary: TTSProvider = primary or KokoroTTSProvider(config)
        default_fb: TTSProvider | None = SapiTTSProvider(config) if config.fallback else None
        self._fallback: TTSProvider | None = fallback if fallback is not None else default_fb
        self._queue: queue.Queue[str | None] = queue.Queue(maxsize=config.max_queue_size)
        self._cancel_event = Event()
        self._worker: Thread | None = None
        self._lock = Lock()

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = Thread(target=self._run_worker, daemon=True)
                self._worker.start()

    def _run_worker(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                if self._cancel_event.is_set():
                    continue
                self._speak_with_fallback(item)
            finally:
                self._queue.task_done()

    def _speak_with_fallback(self, sentence: str) -> None:
        try:
            self._primary.speak(sentence, cancel_event=self._cancel_event)
            return
        except Exception as exc:
            if self._cancel_event.is_set() or self._fallback is None:
                _log.warning("Primary TTS failed (no fallback available): %s", exc)
                return
            _log.warning("Primary TTS failed, falling back to secondary provider: %s", exc)
        try:
            self._fallback.speak(sentence, cancel_event=self._cancel_event)
        except Exception as exc:
            # Final fallback is silent text-only mode (never crash the assistant).
            _log.warning("Fallback TTS failed; continuing in text-only mode: %s", exc)
            return

    def speak(self, text: str, *, wait: bool = True) -> list[str]:
        """Sanitize, split into sentences, and enqueue for spoken playback."""
        sentences = split_sentences(text)
        if not sentences:
            return []

        self._cancel_event.clear()
        self._ensure_worker()
        for sentence in sentences:
            if self._cancel_event.is_set():
                break
            try:
                self._queue.put(sentence, timeout=2.0)
            except queue.Full:
                # Bounded queue: drop oldest/excess rather than blocking indefinitely.
                break

        if wait:
            self._queue.join()
        return sentences

    def stop(self) -> None:
        """Cancel active playback and drain any queued sentences."""
        self._cancel_event.set()
        while True:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except queue.Empty:
                break
        self._primary.stop()
        if self._fallback is not None:
            self._fallback.stop()

    def close(self) -> None:
        """Stop playback and shut down the background worker cleanly."""
        self.stop()
        if self._worker is not None and self._worker.is_alive():
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                pass
            self._worker.join(timeout=2.0)
