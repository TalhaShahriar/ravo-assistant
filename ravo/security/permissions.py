"""Permission gating for Ravo tool execution."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from ravo.tools.registry import RiskLevel, ToolDefinition


class PermissionDecision(BaseModel):
    """Outcome of a permission check for a specific tool call."""

    allowed: bool
    reason: str


ConfirmationCallback = Callable[[ToolDefinition, dict[str, Any]], bool]


class PermissionManager:
    """Enforces risk and confirmation policies before any tool runs."""

    def __init__(
        self,
        *,
        allow_medium_auto: bool = False,
        confirm_fn: ConfirmationCallback | None = None,
    ) -> None:
        self._allow_medium_auto = allow_medium_auto
        self._confirm_fn = confirm_fn

    def set_confirm_fn(self, confirm_fn: ConfirmationCallback | None) -> None:
        """Update the confirmation callback (e.g. attach a GUI dialog after window creation)."""
        self._confirm_fn = confirm_fn

    def authorize(
        self,
        tool: ToolDefinition,
        validated_args: dict[str, Any],
    ) -> PermissionDecision:
        """Authorize a tool call bound to its exact validated arguments."""
        needs_confirm = tool.requires_confirmation or (
            tool.risk_level == RiskLevel.HIGH
            or (tool.risk_level == RiskLevel.MEDIUM and not self._allow_medium_auto)
        )
        if not needs_confirm:
            return PermissionDecision(allowed=True, reason="low-risk allowlisted tool")

        if self._confirm_fn is None:
            return PermissionDecision(
                allowed=False,
                reason=f"Tool {tool.name!r} requires explicit user confirmation.",
            )

        approved = bool(self._confirm_fn(tool, dict(validated_args)))
        if not approved:
            return PermissionDecision(
                allowed=False,
                reason=f"User denied confirmation for {tool.name!r}.",
            )
        return PermissionDecision(allowed=True, reason="explicitly confirmed by user")
