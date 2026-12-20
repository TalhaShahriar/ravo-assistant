"""Configuration loading and validation for Ravo."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field, field_validator


class AssistantConfig(BaseModel):
    """Identity and general assistant settings."""

    name: str = "Ravo"
    language: str = "en"
    response_style: str = "concise"
    timezone: str = "local"
    address_user_as: str | None = None
    personality_traits: str = "calm, composed, precise, subtly witty"


class LLMConfig(BaseModel):
    """Local Ollama LLM settings."""

    provider: str = "ollama"
    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3:1.7b"
    fallback_model: str = "qwen3:4b"
    num_ctx: int = Field(default=4096, ge=512, le=32768)
    num_predict: int = Field(default=512, ge=16, le=4096)
    num_thread: int = Field(default=6, ge=1, le=64)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    think: bool = False
    keep_alive: str = "5m"
    timeout_seconds: float = Field(default=60.0, ge=1.0, le=300.0)
    max_history_turns: int = Field(default=10, ge=1, le=50)

    @field_validator("base_url")
    @classmethod
    def validate_localhost_only(cls, value: str) -> str:
        """Enforce localhost-only LLM connections (no cloud fallback)."""
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or parsed.hostname not in (
            "127.0.0.1",
            "localhost",
            "::1",
        ):
            raise ValueError(
                f"LLM base_url must target localhost (127.0.0.1, localhost, or ::1); got {value!r}"
            )
        return value


class PerformanceConfig(BaseModel):
    """Resource and concurrency limits."""

    max_concurrent_heavy_inference: int = Field(default=1, ge=1)
    max_loaded_llm_models: int = Field(default=1, ge=1)
    low_memory_threshold_mb: int = Field(default=1500, ge=256)
    vision_on_demand: bool = True


class PrivacyConfig(BaseModel):
    """Privacy and filesystem boundary defaults."""

    cloud_fallback: bool = False
    store_audio: bool = False
    store_screenshots: bool = False
    approved_roots: list[str] = Field(default_factory=list)


class STTConfig(BaseModel):
    """Local speech-to-text (faster-whisper + microphone) settings."""

    model: str = "base"
    device: str = "cpu"
    compute_type: str = "int8"
    cpu_threads: int = Field(default=4, ge=1, le=32)
    num_workers: int = Field(default=1, ge=1, le=8)
    beam_size: int = Field(default=1, ge=1, le=10)
    sample_rate: int = Field(default=16000, ge=8000, le=48000)
    channels: int = Field(default=1, ge=1, le=2)
    max_recording_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    language: str | None = "en"
    device_index: int | None = None
    silence_rms_threshold: float = Field(default=0.003, ge=0.0, le=0.5)


class TTSConfig(BaseModel):
    """Local text-to-speech (Kokoro-ONNX + Windows SAPI) settings."""

    provider: str = "kokoro_onnx"
    fallback: str = "sapi"
    model_path: str = "models/kokoro/kokoro-v1.0.onnx"
    voices_path: str = "models/kokoro/voices-v1.0.bin"
    voice: str = "bm_george"
    lang: str = "en-gb"
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    volume: float = Field(default=1.0, ge=0.0, le=1.5)
    max_queue_size: int = Field(default=8, ge=1, le=64)


class WakeConfig(BaseModel):
    """Opt-in wake word and Silero VAD settings."""

    enabled: bool = False
    phrase: str = "Hey Jarvis"
    model_path: str | None = None
    threshold: float = Field(default=0.5, ge=0.05, le=1.0)
    vad_threshold: float = Field(default=0.5, ge=0.05, le=1.0)
    silence_ms: int = Field(default=800, ge=200, le=5000)
    pre_roll_ms: int = Field(default=480, ge=0, le=2000)
    follow_up_seconds: float = Field(default=8.0, ge=0.0, le=30.0)
    cooldown_seconds: float = Field(default=2.0, ge=0.0, le=10.0)


class DesktopConfig(BaseModel):
    """Windows desktop and application control settings."""

    app_aliases: dict[str, str] = Field(default_factory=dict)
    approved_websites: dict[str, str] = Field(
        default_factory=lambda: {
            "github": "https://github.com",
            "google": "https://www.google.com",
            "youtube": "https://www.youtube.com",
        }
    )


class BrowserConfig(BaseModel):
    """Dedicated Playwright Chromium browser automation settings."""

    profile_dir: str = "data/browser_profile"
    headless: bool = False
    timeout_ms: int = Field(default=15000, ge=2000, le=60000)
    max_page_chars: int = Field(default=3000, ge=500, le=20000)


class VisionConfig(BaseModel):
    """On-demand screen awareness settings (no default screenshot retention)."""

    monitor_index: int = Field(default=1, ge=0, le=16)
    max_chars: int = Field(default=4000, ge=500, le=20000)
    tesseract_cmd: str | None = None
    vision_model: str | None = None


class RavoConfig(BaseModel):
    """Root application configuration."""

    assistant: AssistantConfig = Field(default_factory=AssistantConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    wake: WakeConfig = Field(default_factory=WakeConfig)
    desktop: DesktopConfig = Field(default_factory=DesktopConfig)
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)
    performance: PerformanceConfig = Field(default_factory=PerformanceConfig)
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)


def load_config(path: Path | None = None) -> RavoConfig:
    """Load configuration from YAML, falling back to defaults if no file is given."""
    target = path
    if target is None:
        search_dirs: list[Path] = [Path.cwd()]
        from ravo.core.paths import get_app_home, is_frozen

        if is_frozen():
            home = get_app_home()
            if home != Path.cwd():
                search_dirs.insert(0, home)
        for base in search_dirs:
            for name in ("config.yaml", "config.local.yaml"):
                candidate = base / name
                if candidate.exists():
                    target = candidate
                    break
            if target is not None:
                break

    if target is None:
        return RavoConfig()

    if not target.exists():
        raise FileNotFoundError(f"Config file not found: {target}")

    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    if raw is None:
        return RavoConfig()
    if not isinstance(raw, dict):
        raise ValueError(f"Expected mapping in config file: {target}")

    return RavoConfig.model_validate(raw)
