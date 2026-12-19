"""Core service interfaces and state definitions for Ravo."""

from __future__ import annotations

from collections.abc import Iterator
from enum import StrEnum
from threading import Event
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class AssistantState(StrEnum):
    """Explicit lifecycle states for the assistant orchestrator."""

    IDLE = "idle"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    THINKING = "thinking"
    EXECUTING = "executing"
    SPEAKING = "speaking"
    FOLLOW_UP = "follow_up"
    ERROR = "error"


class ChatMessage(BaseModel):
    """A single bounded conversation message."""

    role: str = Field(pattern="^(system|user|assistant|tool)$")
    content: str


class GenerationMetrics(BaseModel):
    """Latency and token throughput measurements for a single LLM response."""

    model: str
    fallback_used: bool = False
    cancelled: bool = False
    total_duration_s: float = 0.0
    prompt_eval_count: int = 0
    eval_count: int = 0
    tokens_per_second: float = 0.0


class StreamChunk(BaseModel):
    """A single streamed text chunk, with optional final metrics on completion."""

    text: str = ""
    done: bool = False
    metrics: GenerationMetrics | None = None


@runtime_checkable
class LLMProvider(Protocol):
    """Protocol for local LLM inference providers."""

    def list_models(self) -> list[str]:
        """Return names of locally available models."""
        ...

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        cancel_event: Event | None = None,
    ) -> tuple[str, GenerationMetrics]:
        """Return a complete assistant reply and metrics for the given messages."""
        ...

    def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        cancel_event: Event | None = None,
    ) -> Iterator[StreamChunk]:
        """Yield streamed response chunks for the given messages."""
        ...


class AudioDeviceInfo(BaseModel):
    """Metadata for an available audio input device."""

    index: int
    name: str
    max_input_channels: int
    default_samplerate: float
    is_default: bool = False


class TranscriptionResult(BaseModel):
    """Result of local speech-to-text transcription."""

    text: str
    language: str | None = None
    duration_s: float = 0.0
    inference_s: float = 0.0
    is_silence: bool = False


@runtime_checkable
class STTProvider(Protocol):
    """Protocol for local speech-to-text providers."""

    def transcribe(self, audio: Any, *, sample_rate: int = 16000) -> TranscriptionResult:
        """Transcribe a mono float32 audio array into text."""
        ...


@runtime_checkable
class TTSProvider(Protocol):
    """Protocol for local text-to-speech providers."""

    def speak(self, text: str, *, cancel_event: Event | None = None) -> None:
        """Synthesize and play `text` locally, stopping early if cancelled."""
        ...

    def stop(self) -> None:
        """Interrupt any active speech playback."""
        ...


class CheckStatus(StrEnum):
    """Outcome status for an individual health check."""

    OK = "ok"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"


class HealthCheckItem(BaseModel):
    """Result of a single health check item."""

    name: str
    status: CheckStatus
    detail: str


class HealthReport(BaseModel):
    """Aggregated CLI health check report."""

    ok: bool
    checks: list[HealthCheckItem]
