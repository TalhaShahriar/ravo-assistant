"""Unit tests for Phase 05 tool registry, permissions, audit, router, and assistant loop."""

from __future__ import annotations

import json
import time
from pathlib import Path
from threading import Event

from pydantic import Field

from ravo.core.assistant import AssistantOrchestrator
from ravo.core.config import RavoConfig
from ravo.core.interfaces import GenerationMetrics
from ravo.core.router import IntentRouter
from ravo.security.audit import AuditLogger, redact_args
from ravo.security.permissions import PermissionManager
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import (
    EmptyToolArgs,
    RiskLevel,
    StrictToolArgs,
    ToolDefinition,
    ToolRegistry,
)
from ravo.tools.system import register_system_tools


class _EchoArgs(StrictToolArgs):
    count: int = Field(ge=1, le=5)


def test_registry_and_executor_reject_unknown_unexpected_and_invalid(tmp_path: Path) -> None:
    registry = ToolRegistry()
    registry.register(
        ToolDefinition(
            name="echo_count",
            description="Echo a bounded count",
            args_schema=_EchoArgs,
            handler=lambda args: {"count": args.count},
            timeout_seconds=2.0,
            risk_level=RiskLevel.LOW,
        )
    )
    audit = AuditLogger(tmp_path / "audit.jsonl")
    executor = ToolExecutor(registry, permissions=PermissionManager(), audit=audit)

    # Unknown tool
    res_unknown = executor.execute("run_shell", {"cmd": "dir"})
    assert res_unknown.ok is False
    assert "Unknown or disallowed tool" in (res_unknown.error or "")

    # Unexpected extra argument
    res_extra = executor.execute("echo_count", {"count": 2, "extra": "bad"})
    assert res_extra.ok is False
    assert "Invalid arguments" in (res_extra.error or "")

    # Invalid value (out of range)
    res_bad_val = executor.execute("echo_count", {"count": 99})
    assert res_bad_val.ok is False
    assert "Invalid arguments" in (res_bad_val.error or "")

    # Valid call
    res_ok = executor.execute("echo_count", {"count": 3})
    assert res_ok.ok is True
    assert res_ok.data == {"count": 3}

    lines = (tmp_path / "audit.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4


def test_permission_manager_blocks_unconfirmed_sensitive_tools() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolDefinition(
            name="sensitive_op",
            description="Requires confirmation",
            args_schema=EmptyToolArgs,
            handler=lambda _a: {"done": True},
            risk_level=RiskLevel.HIGH,
            requires_confirmation=True,
        )
    )

    # Denied when no confirm_fn
    exec_no_cb = ToolExecutor(registry, permissions=PermissionManager(confirm_fn=None))
    res_denied = exec_no_cb.execute("sensitive_op", {})
    assert res_denied.ok is False
    assert "requires explicit user confirmation" in (res_denied.error or "")

    # Denied when user says False
    deny_pm = PermissionManager(confirm_fn=lambda _t, _a: False)
    exec_false = ToolExecutor(registry, permissions=deny_pm)
    assert exec_false.execute("sensitive_op", {}).ok is False

    # Allowed when user says True
    allow_pm = PermissionManager(confirm_fn=lambda _t, _a: True)
    exec_true = ToolExecutor(registry, permissions=allow_pm)
    res_ok = exec_true.execute("sensitive_op", {})
    assert res_ok.ok is True
    assert res_ok.data == {"done": True}


def test_executor_enforces_timeout_and_cancellation() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolDefinition(
            name="slow_tool",
            description="Sleeps past timeout",
            args_schema=EmptyToolArgs,
            handler=lambda _a: (time.sleep(0.5), {"ok": True})[1],
            timeout_seconds=0.05,
        )
    )
    executor = ToolExecutor(registry)

    res_timeout = executor.execute("slow_tool", {})
    assert res_timeout.ok is False
    assert "timed out" in (res_timeout.error or "")

    ev = Event()
    ev.set()
    res_cancel = executor.execute("slow_tool", {}, cancel_event=ev)
    assert res_cancel.ok is False
    assert res_cancel.cancelled is True


def test_audit_redact_args_masks_sensitive_keys() -> None:
    redacted = redact_args({"api_key": "secret123", "password": "pw", "query": "time"})
    assert redacted["api_key"] == "[REDACTED]"
    assert redacted["password"] == "[REDACTED]"
    assert redacted["query"] == "time"


def test_system_tools_and_deterministic_router() -> None:
    registry = ToolRegistry()
    register_system_tools(registry, timezone="Asia/Dhaka")
    executor = ToolExecutor(registry)
    router = IntentRouter(executor)

    for tool_name in (
        "get_current_time",
        "get_current_date",
        "get_system_info",
        "get_cpu_usage",
        "get_memory_usage",
    ):
        res = executor.execute(tool_name, {})
        assert res.ok is True
        assert res.data

    time_match = router.try_handle("What time is it?")
    assert time_match.matched is True
    assert time_match.tool_name == "get_current_time"
    assert "Asia/Dhaka" in time_match.response or "current time" in time_match.response.lower()

    cpu_match = router.try_handle("Check my CPU usage")
    assert cpu_match.matched is True
    assert cpu_match.tool_name == "get_cpu_usage"
    assert "%" in cpu_match.response

    mem_match = router.try_handle("How much memory usage right now?")
    assert mem_match.matched is True
    assert mem_match.tool_name == "get_memory_usage"
    assert "GB" in mem_match.response

    proc_match = router.try_handle("What processor do I have?")
    assert proc_match.matched is True
    assert proc_match.tool_name == "get_system_info"
    assert "cores" in proc_match.response

    llm_match = router.try_handle("Explain quantum entanglement briefly")
    assert llm_match.matched is False


def test_assistant_orchestrator_tool_loop_bounds_and_dedup() -> None:
    registry = ToolRegistry()
    register_system_tools(registry, timezone="Asia/Dhaka")
    executor = ToolExecutor(registry)

    class FakeToolLLM:
        def __init__(self) -> None:
            self.step = 0

        def chat_with_tools(self, messages, *, tools, model=None, cancel_event=None):
            self.step += 1
            if self.step == 1:
                # Emit duplicate + malformed + valid calls in one batch.
                return (
                    "",
                    [
                        {"function": {"name": "get_cpu_usage", "arguments": {}}},
                        {"function": {"name": "get_cpu_usage", "arguments": {}}},
                        {"function": {"name": "get_memory_usage", "arguments": "{bad json"}},
                    ],
                    GenerationMetrics(model="qwen3:1.7b"),
                )
            # Verify tool results were fed back into messages.
            tool_msgs = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
            assert len(tool_msgs) == 3
            assert tool_msgs[0]["ok"] is True
            assert tool_msgs[1]["ok"] is False  # duplicate blocked
            assert tool_msgs[2]["ok"] is False  # malformed args rejected
            return (
                f"CPU is {tool_msgs[0]['data']['cpu_percent']}%.",
                [],
                GenerationMetrics(model="qwen3:1.7b", eval_count=8),
            )

    orch = AssistantOrchestrator(RavoConfig(), FakeToolLLM(), executor)
    resp = orch.handle_turn("Give me a detailed breakdown of CPU and RAM health please.")

    assert resp.routed_deterministically is False
    assert len(resp.tool_results) == 3
    assert resp.tool_results[0].ok is True
    assert "Duplicate tool call blocked" in (resp.tool_results[1].error or "")
    assert "Invalid arguments" in (resp.tool_results[2].error or "")
    assert "CPU is" in resp.text


def test_router_does_not_trigger_on_conversational_questions() -> None:
    reg = ToolRegistry()
    register_system_tools(reg)
    executor = ToolExecutor(reg)
    try:
        router = IntentRouter(executor)
        assert router.match("how do I mute a tab in Chrome?") is None
        assert router.match("why is volume important in audio?") is None
        assert router.match("explain what time it is in Tokyo") is None
        assert router.match("mute audio") == ("mute_audio", {"muted": True})
        assert router.match("set volume to 50") == ("set_volume", {"level": 50})
        assert router.match("what time is it") == ("get_current_time", {})
    finally:
        executor.close()


def test_orchestrator_emits_executing_state_callback() -> None:
    from ravo.core.assistant import AssistantOrchestrator
    from ravo.core.config import RavoConfig
    from ravo.core.interfaces import AssistantState, GenerationMetrics

    seen_states: list[AssistantState] = []

    class ToolOnceProvider:
        def __init__(self) -> None:
            self.calls = 0

        def chat_with_tools(self, messages, *, tools, model=None, cancel_event=None):
            self.calls += 1
            if self.calls == 1:
                return (
                    "",
                    [{"function": {"name": "get_current_time", "arguments": {}}}],
                    GenerationMetrics(model="dummy"),
                )
            return "Done.", [], GenerationMetrics(model="dummy")

    reg = ToolRegistry()
    register_system_tools(reg)
    executor = ToolExecutor(reg)
    try:
        orch = AssistantOrchestrator(
            RavoConfig(),
            ToolOnceProvider(),
            executor,
            on_state=seen_states.append,
        )
        resp = orch.handle_turn("Check clock via tool please")
        assert resp.text == "Done."
        assert AssistantState.EXECUTING in seen_states
        assert AssistantState.THINKING in seen_states
    finally:
        executor.close()
