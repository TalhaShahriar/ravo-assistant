"""Optional live Ollama integration test (skipped unless RAVO_RUN_LIVE_OLLAMA=1)."""

from __future__ import annotations

import os

import pytest

from ravo.brain.ollama_client import OllamaProvider
from ravo.core.config import LLMConfig
from ravo.core.interfaces import ChatMessage

pytestmark = pytest.mark.skipif(
    os.getenv("RAVO_RUN_LIVE_OLLAMA") != "1",
    reason="Set RAVO_RUN_LIVE_OLLAMA=1 with local Ollama running to execute live tests.",
)


def test_live_ollama_chat_roundtrip() -> None:
    provider = OllamaProvider(LLMConfig(model="qwen3:1.7b", num_predict=32))
    models = provider.list_models()
    assert "qwen3:1.7b" in models

    reply, metrics = provider.chat(
        [ChatMessage(role="user", content="Reply with the single word: ready.")]
    )
    assert reply.strip()
    assert metrics.eval_count > 0
    assert metrics.total_duration_s > 0
