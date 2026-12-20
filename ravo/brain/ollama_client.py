"""Local Ollama LLM provider implementation for Ravo."""

from __future__ import annotations

import time
from collections.abc import Iterator
from threading import Event
from typing import Any

import httpx
import ollama

from ravo.core.config import LLMConfig
from ravo.core.interfaces import ChatMessage, GenerationMetrics, StreamChunk


class LLMError(RuntimeError):
    """Base error for local LLM failures."""


class LLMUnavailableError(LLMError):
    """Raised when the local Ollama server cannot be reached."""


class ModelNotFoundError(LLMError):
    """Raised when the requested local model is not available in Ollama."""


class LLMTimeoutError(LLMError):
    """Raised when a local Ollama request times out."""


def _extract_attr(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _is_missing_model_error(exc: ollama.ResponseError) -> bool:
    status = getattr(exc, "status_code", None)
    msg = str(exc).lower()
    return status == 404 or "not found" in msg


def _has_memory_for_fallback(model_name: str, min_available_mb: int = 3200) -> bool:
    """Guard against llama-server OOM crashes (0xc0000409) when falling back to larger models."""
    if "1.7b" in model_name.lower() or "1b" in model_name.lower() or "0.5b" in model_name.lower():
        return True
    try:
        import psutil

        avail_mb = psutil.virtual_memory().available / (1024 * 1024)
        return avail_mb >= min_available_mb
    except Exception:
        return True


def _strip_thinking_prefix(text: str) -> str:
    end_idx = text.find("</think>")
    if end_idx != -1:
        return text[end_idx + len("</think>") :].lstrip()
    return text


class OllamaProvider:
    """Localhost-only Ollama client implementing `LLMProvider`."""

    def __init__(self, config: LLMConfig, client: ollama.Client | None = None) -> None:
        self.config = config
        self._client = client or ollama.Client(
            host=config.base_url,
            timeout=config.timeout_seconds,
        )

    def list_models(self) -> list[str]:
        """Return names of locally available Ollama models."""
        try:
            response = self._client.list()
        except (httpx.ConnectError, ConnectionError, OSError) as exc:
            raise LLMUnavailableError(
                f"Ollama is unreachable at {self.config.base_url}. "
                "Start Ollama and try again."
            ) from exc
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"Timed out listing Ollama models: {exc}") from exc

        models = _extract_attr(response, "models", []) or []
        names: list[str] = []
        for item in models:
            name = _extract_attr(item, "model") or _extract_attr(item, "name")
            if name:
                names.append(str(name))
        return names

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        cancel_event: Event | None = None,
    ) -> tuple[str, GenerationMetrics]:
        """Collect streamed chunks into a single reply and return final metrics."""
        parts: list[str] = []
        final_metrics: GenerationMetrics | None = None
        for chunk in self.stream_chat(messages, model=model, cancel_event=cancel_event):
            if chunk.text:
                parts.append(chunk.text)
            if chunk.done and chunk.metrics is not None:
                final_metrics = chunk.metrics

        if final_metrics is None:
            final_metrics = GenerationMetrics(model=model or self.config.model)
        return "".join(parts), final_metrics

    def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        model: str | None = None,
        cancel_event: Event | None = None,
    ) -> tuple[str, list[dict[str, Any]], GenerationMetrics]:
        """Run a non-streaming Ollama chat turn that may return native tool calls."""
        target_model = model or self.config.model
        allow_fallback = (
            model is None
            and bool(self.config.fallback_model)
            and self.config.fallback_model != target_model
        )
        try:
            return self._chat_with_tools_once(
                messages,
                tools=tools,
                model_name=target_model,
                fallback_used=False,
                cancel_event=cancel_event,
            )
        except ModelNotFoundError:
            if not allow_fallback or not _has_memory_for_fallback(self.config.fallback_model):
                raise
            return self._chat_with_tools_once(
                messages,
                tools=tools,
                model_name=self.config.fallback_model,
                fallback_used=True,
                cancel_event=cancel_event,
            )

    def _chat_with_tools_once(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        model_name: str,
        fallback_used: bool,
        cancel_event: Event | None = None,
    ) -> tuple[str, list[dict[str, Any]], GenerationMetrics]:
        if cancel_event is not None and cancel_event.is_set():
            return (
                "",
                [],
                GenerationMetrics(model=model_name, fallback_used=fallback_used, cancelled=True),
            )

        options = {
            "num_ctx": self.config.num_ctx,
            "num_predict": self.config.num_predict,
            "num_thread": self.config.num_thread,
            "temperature": self.config.temperature,
        }
        start = time.perf_counter()
        try:
            response = self._client.chat(
                model=model_name,
                messages=messages,
                tools=tools or None,
                stream=False,
                think=self.config.think,
                options=options,
                keep_alive=self.config.keep_alive,
            )
        except ollama.ResponseError as exc:
            if _is_missing_model_error(exc):
                raise ModelNotFoundError(
                    f"Model {model_name!r} is not installed in Ollama. "
                    f"Run: ollama pull {model_name}"
                ) from exc
            raise LLMError(f"Ollama error for {model_name!r}: {exc}") from exc
        except (httpx.ConnectError, ConnectionError, OSError) as exc:
            raise LLMUnavailableError(
                f"Ollama is unreachable at {self.config.base_url}. Start Ollama and try again."
            ) from exc
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"Ollama request timed out for {model_name!r}: {exc}") from exc

        wall_s = time.perf_counter() - start
        msg = _extract_attr(response, "message")
        raw_content = str(_extract_attr(msg, "content", "") or "") if msg is not None else ""
        content = _strip_thinking_prefix(raw_content) if not self.config.think else raw_content
        raw_calls = _extract_attr(msg, "tool_calls", None) if msg is not None else None

        parsed_calls: list[dict[str, Any]] = []
        for call in raw_calls or []:
            fn = _extract_attr(call, "function")
            if fn is not None:
                parsed_calls.append(
                    {
                        "function": {
                            "name": _extract_attr(fn, "name", ""),
                            "arguments": _extract_attr(fn, "arguments", {}),
                        }
                    }
                )

        eval_count = int(_extract_attr(response, "eval_count", 0) or 0)
        prompt_eval_count = int(_extract_attr(response, "prompt_eval_count", 0) or 0)
        eval_duration_ns = int(_extract_attr(response, "eval_duration", 0) or 0)
        total_duration_ns = int(_extract_attr(response, "total_duration", 0) or 0)
        total_s = total_duration_ns / 1e9 if total_duration_ns > 0 else wall_s
        tps = (
            eval_count / (eval_duration_ns / 1e9)
            if eval_duration_ns > 0 and eval_count > 0
            else (eval_count / wall_s if wall_s > 0 and eval_count > 0 else 0.0)
        )
        metrics = GenerationMetrics(
            model=model_name,
            fallback_used=fallback_used,
            total_duration_s=round(total_s, 3),
            prompt_eval_count=prompt_eval_count,
            eval_count=eval_count,
            tokens_per_second=round(tps, 2),
        )
        return content, parsed_calls, metrics

    def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        cancel_event: Event | None = None,
    ) -> Iterator[StreamChunk]:
        """Stream response chunks from localhost Ollama with optional fallback."""
        target_model = model or self.config.model
        allow_fallback = (
            model is None
            and bool(self.config.fallback_model)
            and self.config.fallback_model != target_model
        )

        try:
            yield from self._stream_once(
                messages,
                model_name=target_model,
                fallback_used=False,
                cancel_event=cancel_event,
            )
        except ModelNotFoundError:
            if not allow_fallback or not _has_memory_for_fallback(self.config.fallback_model):
                raise
            yield from self._stream_once(
                messages,
                model_name=self.config.fallback_model,
                fallback_used=True,
                cancel_event=cancel_event,
            )

    def _stream_once(
        self,
        messages: list[ChatMessage],
        *,
        model_name: str,
        fallback_used: bool,
        cancel_event: Event | None,
    ) -> Iterator[StreamChunk]:
        if cancel_event is not None and cancel_event.is_set():
            yield StreamChunk(
                text="",
                done=True,
                metrics=GenerationMetrics(
                    model=model_name,
                    fallback_used=fallback_used,
                    cancelled=True,
                ),
            )
            return

        payload = [{"role": m.role, "content": m.content} for m in messages]
        options = {
            "num_ctx": self.config.num_ctx,
            "num_predict": self.config.num_predict,
            "num_thread": self.config.num_thread,
            "temperature": self.config.temperature,
        }

        start = time.perf_counter()
        try:
            stream = self._client.chat(
                model=model_name,
                messages=payload,
                stream=True,
                think=self.config.think,
                options=options,
                keep_alive=self.config.keep_alive,
            )
        except ollama.ResponseError as exc:
            if _is_missing_model_error(exc):
                raise ModelNotFoundError(
                    f"Model {model_name!r} is not installed in Ollama. "
                    f"Run: ollama pull {model_name}"
                ) from exc
            raise LLMError(f"Ollama error for {model_name!r}: {exc}") from exc
        except (httpx.ConnectError, ConnectionError, OSError) as exc:
            raise LLMUnavailableError(
                f"Ollama is unreachable at {self.config.base_url}. "
                "Start Ollama and try again."
            ) from exc
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"Ollama request timed out for {model_name!r}: {exc}") from exc

        prompt_eval_count = 0
        eval_count = 0
        eval_duration_ns = 0
        total_duration_ns = 0
        cancelled = False
        filter_thinking = not self.config.think
        seen_end_think = False
        pending_buf = ""

        try:
            for part in stream:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break

                msg = _extract_attr(part, "message")
                text = _extract_attr(msg, "content", "") if msg is not None else ""
                is_done = bool(_extract_attr(part, "done", False))

                if is_done:
                    prompt_eval_count = int(_extract_attr(part, "prompt_eval_count", 0) or 0)
                    eval_count = int(_extract_attr(part, "eval_count", 0) or 0)
                    eval_duration_ns = int(_extract_attr(part, "eval_duration", 0) or 0)
                    total_duration_ns = int(_extract_attr(part, "total_duration", 0) or 0)

                if text:
                    chunk_text = str(text)
                    if not filter_thinking or seen_end_think:
                        yield StreamChunk(text=chunk_text, done=False)
                    else:
                        pending_buf += chunk_text
                        end_idx = pending_buf.find("</think>")
                        if end_idx != -1:
                            seen_end_think = True
                            after = pending_buf[end_idx + len("</think>") :].lstrip()
                            pending_buf = ""
                            if after:
                                yield StreamChunk(text=after, done=False)

            if filter_thinking and not seen_end_think and pending_buf:
                # Model did not emit </think> (e.g. qwen3:1.7b or cancelled early): flush text.
                yield StreamChunk(text=pending_buf, done=False)
        except ollama.ResponseError as exc:
            if _is_missing_model_error(exc):
                raise ModelNotFoundError(
                    f"Model {model_name!r} is not installed in Ollama. "
                    f"Run: ollama pull {model_name}"
                ) from exc
            raise LLMError(f"Ollama error for {model_name!r}: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"Ollama stream timed out for {model_name!r}: {exc}") from exc
        except (httpx.ConnectError, ConnectionError, OSError) as exc:
            raise LLMUnavailableError(
                f"Lost connection to Ollama at {self.config.base_url}."
            ) from exc
        finally:
            close_fn = getattr(stream, "close", None)
            if callable(close_fn):
                close_fn()

        wall_s = time.perf_counter() - start
        total_s = total_duration_ns / 1e9 if total_duration_ns > 0 else wall_s
        if eval_duration_ns > 0 and eval_count > 0:
            tps = eval_count / (eval_duration_ns / 1e9)
        elif wall_s > 0 and eval_count > 0:
            tps = eval_count / wall_s
        else:
            tps = 0.0

        metrics = GenerationMetrics(
            model=model_name,
            fallback_used=fallback_used,
            cancelled=cancelled,
            total_duration_s=round(total_s, 3),
            prompt_eval_count=prompt_eval_count,
            eval_count=eval_count,
            tokens_per_second=round(tps, 2),
        )
        yield StreamChunk(text="", done=True, metrics=metrics)
