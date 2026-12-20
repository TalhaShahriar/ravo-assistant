"""Validated, permission-gated, timeout-bounded tool executor for Ravo."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from threading import Event
from typing import Any

from pydantic import ValidationError

from ravo.security.audit import AuditLogger
from ravo.security.permissions import PermissionManager
from ravo.tools.registry import ToolRegistry, ToolResult

_log = logging.getLogger(__name__)


class ToolExecutor:
    """Validates, authorizes, executes, and audits registered tools."""

    def __init__(
        self,
        registry: ToolRegistry,
        permissions: PermissionManager | None = None,
        audit: AuditLogger | None = None,
        history_recorder: Callable[[str, bool, float], None] | None = None,
        *,
        max_workers: int = 4,
    ) -> None:
        self.registry = registry
        self.permissions = permissions or PermissionManager()
        self.audit = audit
        self._history_recorder = history_recorder
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, max_workers),
            thread_name_prefix="ravo-tool",
        )

    def close(self) -> None:
        """Shut down the reusable tool execution thread pool."""
        self._pool.shutdown(wait=False, cancel_futures=True)

    def execute(
        self,
        tool_name: str,
        raw_args: Any = None,
        *,
        cancel_event: Event | None = None,
    ) -> ToolResult:
        """Validate arguments, check permissions, and run `tool_name` with timeout."""
        start = time.perf_counter()

        if cancel_event is not None and cancel_event.is_set():
            return ToolResult(
                tool_name=tool_name,
                ok=False,
                error="Tool execution cancelled before start.",
                cancelled=True,
            )

        tool = self.registry.get(tool_name)
        if tool is None:
            err = f"Unknown or disallowed tool: {tool_name!r}"
            self._log(tool_name, {}, allowed=False, ok=False, duration_s=0.0, error=err)
            return ToolResult(tool_name=tool_name, ok=False, error=err)

        args_dict = {} if raw_args is None else raw_args
        if not isinstance(args_dict, dict):
            err = (
                f"Invalid arguments for {tool_name!r}: "
                f"expected object, got {type(args_dict).__name__}"
            )
            self._log(tool_name, {}, allowed=False, ok=False, duration_s=0.0, error=err)
            return ToolResult(tool_name=tool_name, ok=False, error=err)

        try:
            validated_model = tool.args_schema.model_validate(args_dict)
        except ValidationError as exc:
            err = f"Invalid arguments for {tool_name!r}: {exc.errors()[0]['msg']}"
            self._log(tool_name, args_dict, allowed=False, ok=False, duration_s=0.0, error=err)
            return ToolResult(tool_name=tool_name, ok=False, error=err)

        validated_dict = validated_model.model_dump()
        decision = self.permissions.authorize(tool, validated_dict)
        if not decision.allowed:
            self._log(
                tool_name,
                validated_dict,
                allowed=False,
                ok=False,
                duration_s=0.0,
                error=decision.reason,
            )
            return ToolResult(tool_name=tool_name, ok=False, error=decision.reason)

        future = self._pool.submit(tool.handler, validated_model)
        try:
            data = future.result(timeout=tool.timeout_seconds)
            elapsed = round(time.perf_counter() - start, 4)
            self._log(tool_name, validated_dict, allowed=True, ok=True, duration_s=elapsed)
            return ToolResult(tool_name=tool_name, ok=True, data=data, duration_s=elapsed)
        except FuturesTimeoutError:
            future.cancel()
            elapsed = round(time.perf_counter() - start, 4)
            err = f"Tool {tool_name!r} timed out after {tool.timeout_seconds}s"
            self._log(
                tool_name, validated_dict, allowed=True, ok=False, duration_s=elapsed, error=err
            )
            return ToolResult(tool_name=tool_name, ok=False, error=err, duration_s=elapsed)
        except Exception as exc:
            elapsed = round(time.perf_counter() - start, 4)
            err = f"Tool {tool_name!r} failed: {exc}"
            self._log(
                tool_name, validated_dict, allowed=True, ok=False, duration_s=elapsed, error=err
            )
            return ToolResult(tool_name=tool_name, ok=False, error=err, duration_s=elapsed)

    def _log(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        allowed: bool,
        ok: bool,
        duration_s: float,
        error: str | None = None,
    ) -> None:
        if self.audit is not None:
            self.audit.record(
                tool_name=tool_name,
                args=args,
                allowed=allowed,
                ok=ok,
                duration_s=duration_s,
                error=error,
            )
        if self._history_recorder is not None:
            try:
                self._history_recorder(tool_name, ok, duration_s)
            except Exception as exc:
                _log.debug("Failed to record tool history for %s: %s", tool_name, exc)
