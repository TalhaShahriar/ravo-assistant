"""Central orchestrator combining deterministic routing and bounded LLM tool calling."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from threading import Event, Semaphore
from typing import Any

from pydantic import BaseModel, Field

from ravo.brain.conversation import ConversationHistory
from ravo.brain.prompts import build_system_prompt
from ravo.core.config import RavoConfig
from ravo.core.interfaces import AssistantState, GenerationMetrics
from ravo.core.router import IntentRouter
from ravo.memory.summaries import ConversationStore
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import ToolResult

_log = logging.getLogger(__name__)
MAX_TOOL_CALLS_PER_REQUEST = 3


class AssistantResponse(BaseModel):
    """Final response from `AssistantOrchestrator` for one user turn."""

    text: str
    routed_deterministically: bool = False
    tool_results: list[ToolResult] = Field(default_factory=list)
    metrics: GenerationMetrics | None = None
    cancelled: bool = False


class AssistantOrchestrator:
    """Coordinates IntentRouter, bounded Ollama tool-calling loop, and ConversationHistory."""

    def __init__(
        self,
        config: RavoConfig,
        provider: Any,
        executor: ToolExecutor,
        *,
        router: IntentRouter | None = None,
        max_tool_calls: int = MAX_TOOL_CALLS_PER_REQUEST,
        preferences: dict[str, str] | None = None,
        project_context: str = "",
        conversation_store: ConversationStore | None = None,
        conversation_id: int | None = None,
        on_state: Callable[[AssistantState], None] | None = None,
    ) -> None:
        self.config = config
        self.provider = provider
        self.executor = executor
        self.router = router or IntentRouter(executor)
        self.max_tool_calls = max(1, min(max_tool_calls, MAX_TOOL_CALLS_PER_REQUEST))
        self._conversation_store = conversation_store
        self._conversation_id = conversation_id
        self._on_state = on_state
        self._inference_gate = Semaphore(
            max(1, config.performance.max_concurrent_heavy_inference)
        )
        self.history = ConversationHistory(
            build_system_prompt(
                config.assistant,
                preferences=preferences,
                project_context=project_context,
            ),
            max_turns=config.llm.max_history_turns,
        )

    def _emit_state(self, state: AssistantState) -> None:
        if self._on_state is not None:
            try:
                self._on_state(state)
            except Exception as exc:
                _log.debug("State callback failed for %s: %s", state, exc)

    def _persist(self, role: str, content: str) -> None:
        if self._conversation_store is None or not content:
            return
        try:
            if self._conversation_id is None:
                self._conversation_id = self._conversation_store.start_conversation()
            self._conversation_store.append_message(self._conversation_id, role, content)
        except Exception as exc:
            _log.debug("Failed to persist conversation message: %s", exc)

    def handle_turn(
        self,
        user_text: str,
        *,
        model: str | None = None,
        cancel_event: Event | None = None,
    ) -> AssistantResponse:
        """Process one user turn via deterministic router or bounded tool-calling LLM loop."""
        route = self.router.try_handle(user_text, cancel_event=cancel_event)
        if route.matched:
            self.history.add_user(user_text)
            self.history.add_assistant(route.response)
            self._persist("user", user_text)
            self._persist("assistant", route.response)
            results = [route.tool_result] if route.tool_result is not None else []
            return AssistantResponse(
                text=route.response,
                routed_deterministically=True,
                tool_results=results,
            )

        self.history.add_user(user_text)
        self._persist("user", user_text)
        messages: list[dict[str, Any]] = [
            {"role": m.role, "content": m.content} for m in self.history.to_messages()
        ]
        tools_schema = self.executor.registry.to_ollama_tools()

        if not hasattr(self.provider, "chat_with_tools") or not tools_schema:
            with self._inference_gate:
                reply, metrics = self.provider.chat(
                    self.history.to_messages(),
                    model=model,
                    cancel_event=cancel_event,
                )
            if reply and not metrics.cancelled:
                self.history.add_assistant(reply)
                self._persist("assistant", reply)
            return AssistantResponse(
                text=reply,
                metrics=metrics,
                cancelled=metrics.cancelled,
            )

        seen_calls: set[tuple[str, str]] = set()
        executed_results: list[ToolResult] = []
        calls_used = 0
        last_metrics: GenerationMetrics | None = None

        while True:
            if cancel_event is not None and cancel_event.is_set():
                return AssistantResponse(
                    text="",
                    tool_results=executed_results,
                    metrics=last_metrics,
                    cancelled=True,
                )

            available_tools = tools_schema if calls_used < self.max_tool_calls else []
            with self._inference_gate:
                reply, tool_calls, last_metrics = self.provider.chat_with_tools(
                    messages,
                    tools=available_tools,
                    model=model,
                    cancel_event=cancel_event,
                )
            if last_metrics.cancelled:
                return AssistantResponse(
                    text=reply,
                    tool_results=executed_results,
                    metrics=last_metrics,
                    cancelled=True,
                )

            if not tool_calls or calls_used >= self.max_tool_calls:
                final_text = reply.strip()
                if final_text:
                    self.history.add_assistant(final_text)
                    self._persist("assistant", final_text)
                return AssistantResponse(
                    text=final_text,
                    tool_results=executed_results,
                    metrics=last_metrics,
                )

            messages.append({"role": "assistant", "content": reply, "tool_calls": tool_calls})

            for call in tool_calls:
                if calls_used >= self.max_tool_calls:
                    break
                if cancel_event is not None and cancel_event.is_set():
                    return AssistantResponse(
                        text="",
                        tool_results=executed_results,
                        metrics=last_metrics,
                        cancelled=True,
                    )

                fn = call.get("function", {})
                tool_name = str(fn.get("name", ""))
                raw_args = fn.get("arguments", {})
                if isinstance(raw_args, str):
                    if not raw_args.strip():
                        raw_args = {}
                    else:
                        try:
                            raw_args = json.loads(raw_args)
                        except json.JSONDecodeError:
                            pass  # Leave as str so ToolExecutor rejects malformed JSON.

                dedup_key = (
                    tool_name,
                    json.dumps(raw_args, sort_keys=True, default=str)
                    if isinstance(raw_args, dict)
                    else str(raw_args),
                )
                if dedup_key in seen_calls:
                    dup_result = ToolResult(
                        tool_name=tool_name,
                        ok=False,
                        error=f"Duplicate tool call blocked: {tool_name!r}",
                    )
                    executed_results.append(dup_result)
                    messages.append({"role": "tool", "content": dup_result.model_dump_json()})
                    calls_used += 1
                    continue

                seen_calls.add(dedup_key)
                self._emit_state(AssistantState.EXECUTING)
                result = self.executor.execute(tool_name, raw_args, cancel_event=cancel_event)
                executed_results.append(result)
                messages.append({"role": "tool", "content": result.model_dump_json()})
                calls_used += 1
            self._emit_state(AssistantState.THINKING)
