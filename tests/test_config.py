"""Tests for Ravo configuration loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from ravo.core.config import RavoConfig, load_config


def test_default_config_values() -> None:
    cfg = RavoConfig()
    assert cfg.assistant.name == "Ravo"
    assert cfg.llm.provider == "ollama"
    assert cfg.llm.model == "qwen3:1.7b"
    assert cfg.llm.fallback_model == "qwen3:4b"
    assert cfg.llm.think is False
    assert cfg.stt.model == "base"
    assert cfg.stt.compute_type == "int8"
    assert cfg.stt.sample_rate == 16000
    assert cfg.tts.provider == "kokoro_onnx"
    assert cfg.tts.voice == "bm_george"
    assert cfg.tts.fallback == "sapi"
    assert cfg.wake.enabled is False
    assert cfg.wake.phrase == "Hey Jarvis"
    assert cfg.wake.silence_ms == 800
    assert cfg.privacy.cloud_fallback is False


def test_load_config_from_example_yaml() -> None:
    cfg = load_config(Path("config.example.yaml"))
    assert cfg.assistant.name == "Ravo"
    assert cfg.llm.base_url == "http://127.0.0.1:11434"
    assert cfg.performance.max_loaded_llm_models == 1


def test_load_config_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "does_not_exist.yaml")


def test_load_config_invalid_yaml_type_raises(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad.yaml"
    bad_file.write_text("- not\n- a\n- mapping\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Expected mapping"):
        load_config(bad_file)


def test_llm_config_rejects_non_localhost_url() -> None:
    with pytest.raises(ValueError, match="localhost"):
        RavoConfig.model_validate({"llm": {"base_url": "https://api.example.com"}})

