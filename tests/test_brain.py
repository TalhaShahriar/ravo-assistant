"""Mocked unit tests for Ravo local AI brain components."""

from __future__ import annotations

from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import ollama
import pytest

from ravo.brain.conversation import ConversationHistory
from ravo.brain.ollama_client import (
    LLMTimeoutError,
    LLMUnavailableError,
    ModelNotFoundError,
    OllamaProvider,
)
from ravo.brain.prompts import build_system_prompt
from ravo.core.config import AssistantConfig, LLMConfig
from ravo.core.interfaces import ChatMessage, LLMProvider


def test_build_system_prompt_contains_identity() -> None:
    prompt = build_system_prompt(AssistantConfig(name="Ravo", response_style="concise"))
    assert "Ravo" in prompt
    assert "concise" in prompt


def test_conversation_history_bounds_turns_and_chars() -> None:
    history = ConversationHistory("sys", max_turns=2, max_chars=250)
    for idx in range(5):
        history.add_user(f"user {idx}")
        history.add_assistant(f"assistant {idx}")

    msgs = history.to_messages()
    assert msgs[0] == ChatMessage(role="system", content="sys")
    assert len(msgs) == 5  # system + 2 turns (4 messages)
    assert msgs[1].content == "user 3"
    assert msgs[-1].content == "assistant 4"

    history.clear()
    assert history.message_count == 0


def test_ollama_provider_implements_protocol() -> None:
    provider = OllamaProvider(LLMConfig(), client=MagicMock())
    assert isinstance(provider, LLMProvider)


def test_ollama_provider_stream_and_metrics() -> None:
    mock_client = MagicMock()
    mock_client.chat.return_value = iter(
        [
            {"message": {"content": "Hello "}, "done": False},
            {
                "message": {"content": "Sir."},
                "done": True,
                "prompt_eval_count": 20,
                "eval_count": 10,
                "eval_duration": 500_000_000,
                "total_duration": 1_000_000_000,
            },
        ]
    )
    provider = OllamaProvider(LLMConfig(), client=mock_client)
    reply, metrics = provider.chat([ChatMessage(role="user", content="hi")])

    assert reply == "Hello Sir."
    assert metrics.model == "qwen3:1.7b"
    assert metrics.fallback_used is False
    assert metrics.cancelled is False
    assert metrics.eval_count == 10
    assert metrics.tokens_per_second == 20.0

    call_kwargs = mock_client.chat.call_args.kwargs
    assert call_kwargs["options"]["num_ctx"] == 4096
    assert call_kwargs["options"]["num_thread"] == 6
    assert call_kwargs["think"] is False
    assert call_kwargs["keep_alive"] == "5m"


def test_ollama_provider_falls_back_on_missing_primary_model() -> None:
    mock_client = MagicMock()
    mock_client.chat.side_effect = [
        ollama.ResponseError("model 'qwen3:4b' not found", status_code=404),
        iter(
            [
                {
                    "message": {"content": "Fallback ok"},
                    "done": True,
                    "prompt_eval_count": 12,
                    "eval_count": 4,
                    "eval_duration": 200_000_000,
                    "total_duration": 400_000_000,
                }
            ]
        ),
    ]
    provider = OllamaProvider(LLMConfig(), client=mock_client)
    reply, metrics = provider.chat([ChatMessage(role="user", content="hi")])

    assert reply == "Fallback ok"
    assert metrics.model == "qwen3:4b"
    assert metrics.fallback_used is True


def test_ollama_provider_explicit_missing_model_raises() -> None:
    mock_client = MagicMock()
    mock_client.chat.side_effect = ollama.ResponseError("not found", status_code=404)
    provider = OllamaProvider(LLMConfig(), client=mock_client)

    with pytest.raises(ModelNotFoundError):
        provider.chat([ChatMessage(role="user", content="hi")], model="missing:1b")


def test_ollama_provider_handles_unreachable_and_timeout() -> None:
    mock_client = MagicMock()
    mock_client.chat.side_effect = httpx.ConnectError("connection refused")
    provider = OllamaProvider(LLMConfig(), client=mock_client)
    with pytest.raises(LLMUnavailableError):
        provider.chat([ChatMessage(role="user", content="hi")])

    mock_client.chat.side_effect = httpx.ReadTimeout("timed out")
    with pytest.raises(LLMTimeoutError):
        provider.chat([ChatMessage(role="user", content="hi")])


def test_ollama_provider_cancellation_stops_stream() -> None:
    cancel_event = Event()
    closed = False

    class FakeStream:
        def __init__(self) -> None:
            self._idx = 0

        def __iter__(self):
            return self

        def __next__(self):
            self._idx += 1
            if self._idx == 1:
                return SimpleNamespace(message=SimpleNamespace(content="Part 1 "), done=False)
            cancel_event.set()
            return SimpleNamespace(message=SimpleNamespace(content="Part 2"), done=True)

        def close(self) -> None:
            nonlocal closed
            closed = True

    mock_client = MagicMock()
    mock_client.chat.return_value = FakeStream()
    provider = OllamaProvider(LLMConfig(), client=mock_client)

    reply, metrics = provider.chat(
        [ChatMessage(role="user", content="hi")],
        cancel_event=cancel_event,
    )
    assert reply == "Part 1 "
    assert metrics.cancelled is True
    assert closed is True


def test_ollama_provider_hides_thinking_when_think_false() -> None:
    mock_client = MagicMock()
    mock_client.chat.return_value = iter(
        [
            {"message": {"content": "Internal reasoning... "}, "done": False},
            {"message": {"content": "more thought\n</think>\n\nHi "}, "done": False},
            {"message": {"content": "there!"}, "done": True, "eval_count": 20},
        ]
    )
    provider = OllamaProvider(LLMConfig(think=False), client=mock_client)
    reply, metrics = provider.chat([ChatMessage(role="user", content="hiii")])

    assert reply == "Hi there!"
    assert metrics.eval_count == 20


def test_ollama_provider_chat_with_tools_falls_back_on_missing_primary() -> None:
    calls: list[str] = []

    class ToolFallbackClient:
        def chat(self, **kwargs):
            model = kwargs["model"]
            calls.append(model)
            if model == "qwen3:4b":
                raise ollama.ResponseError("model 'qwen3:4b' not found", status_code=404)
            return {
                "message": {"content": "ready from fallback", "tool_calls": []},
                "eval_count": 3,
                "prompt_eval_count": 4,
            }

    provider = OllamaProvider(
        LLMConfig(model="qwen3:4b", fallback_model="qwen3:1.7b"),
        client=ToolFallbackClient(),  # type: ignore[arg-type]
    )
    reply, tool_calls, metrics = provider.chat_with_tools(
        [{"role": "user", "content": "hi"}],
        tools=[],
    )
    assert calls == ["qwen3:4b", "qwen3:1.7b"]
    assert reply == "ready from fallback"
    assert tool_calls == []
    assert metrics.model == "qwen3:1.7b"
    assert metrics.fallback_used is True


def test_ollama_provider_stream_catches_lazy_missing_model_error() -> None:
    calls: list[str] = []

    class Lazy404Client:
        def chat(self, **kwargs):
            model = kwargs["model"]
            calls.append(model)
            if model == "qwen3:4b":
                def _lazy_fail():
                    if False:
                        yield {}
                    raise ollama.ResponseError("model 'qwen3:4b' not found", status_code=404)

                return _lazy_fail()
            return iter([{"message": {"content": "ok"}, "done": True, "eval_count": 1}])

    provider = OllamaProvider(
        LLMConfig(model="qwen3:4b", fallback_model="qwen3:1.7b"),
        client=Lazy404Client(),  # type: ignore[arg-type]
    )
    reply, metrics = provider.chat([ChatMessage(role="user", content="hi")])
    assert calls == ["qwen3:4b", "qwen3:1.7b"]
    assert reply == "ok"
    assert metrics.fallback_used is True

