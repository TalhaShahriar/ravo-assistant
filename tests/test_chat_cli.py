"""Mocked tests for the interactive CLI chat loop."""

from __future__ import annotations

from io import StringIO

from rich.console import Console

from ravo.cli import run_chat_loop
from ravo.core.config import RavoConfig
from ravo.core.interfaces import GenerationMetrics, StreamChunk


class FakeProvider:
    """In-memory fake LLMProvider for testing CLI chat interactions."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], str | None]] = []

    def list_models(self) -> list[str]:
        return ["qwen3:4b", "qwen3:1.7b"]

    def chat(self, messages, *, model=None, cancel_event=None):
        return "ok", GenerationMetrics(model=model or "qwen3:4b")

    def stream_chat(self, messages, *, model=None, cancel_event=None):
        self.calls.append(([m.content for m in messages], model))
        used_model = model or "qwen3:1.7b"
        yield StreamChunk(text="Hello from ", done=False)
        yield StreamChunk(text=used_model, done=False)
        yield StreamChunk(
            text="",
            done=True,
            metrics=GenerationMetrics(
                model=used_model,
                total_duration_s=0.5,
                eval_count=6,
                tokens_per_second=12.0,
            ),
        )


def test_cli_chat_multi_turn_model_switch_and_exit() -> None:
    inputs = iter(
        [
            "Hello Ravo",
            "/fallback",
            "Second turn",
            "/stats",
            "/clear",
            "/exit",
        ]
    )
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, no_color=True)
    provider = FakeProvider()

    exit_code = run_chat_loop(
        RavoConfig(),
        provider,
        console=console,
        input_fn=lambda _prompt: next(inputs),
    )

    assert exit_code == 0
    assert len(provider.calls) == 2
    assert provider.calls[0][1] is None  # primary model
    assert provider.calls[1][1] == "qwen3:4b"  # switched to fallback
    # Second turn should include first turn's user + assistant messages
    assert "Hello Ravo" in provider.calls[1][0]
    assert "Hello from qwen3:1.7b" in provider.calls[1][0]

    output = buf.getvalue()
    assert "Switched model to qwen3:4b" in output
    assert "Conversation history cleared." in output
    assert "Goodbye." in output


def test_cli_chat_cancellation_via_keyboard_interrupt() -> None:
    class InterruptProvider(FakeProvider):
        def stream_chat(self, messages, *, model=None, cancel_event=None):
            yield StreamChunk(text="Partial ", done=False)
            raise KeyboardInterrupt

    inputs = iter(["Tell me a story", "/bye"])
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, no_color=True)

    exit_code = run_chat_loop(
        RavoConfig(),
        InterruptProvider(),
        console=console,
        input_fn=lambda _prompt: next(inputs),
    )

    assert exit_code == 0
    output = buf.getvalue()
    assert "[generation cancelled]" in output
    assert "Goodbye." in output
