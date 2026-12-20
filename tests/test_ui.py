"""Unit tests for Phase 15 PySide6 desktop UI helpers (headless-safe)."""

from __future__ import annotations

from ravo.security.permissions import PermissionManager
from ravo.tools.registry import EmptyToolArgs, RiskLevel, ToolDefinition
from ravo.ui.widgets import DARK_HUD_QSS, build_confirmation_text
from ravo.ui.window import _format_hud_title, format_chat_line


def test_dark_hud_stylesheet_and_confirmation_text() -> None:
    assert "#080e16" in DARK_HUD_QSS
    assert "#22d3ee" in DARK_HUD_QSS
    assert _format_hud_title("Ravo") == "R.A.V.O."

    text = build_confirmation_text("system_power", "high", {"action": "shutdown"})
    assert "HIGH-risk tool" in text
    assert "system_power" in text
    assert "shutdown" in text


def test_format_chat_line_escapes_html_and_preserves_newlines() -> None:
    rendered = format_chat_line("Ravo", "<script>alert('x')</script>\nline 2")
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "<br>" in rendered


def test_permission_manager_set_confirm_fn_switches_handler() -> None:
    tool = ToolDefinition(
        name="danger",
        description="Sensitive action",
        args_schema=EmptyToolArgs,
        handler=lambda _a: {"ok": True},
        risk_level=RiskLevel.HIGH,
        requires_confirmation=True,
    )
    pm = PermissionManager(confirm_fn=None)
    assert pm.authorize(tool, {}).allowed is False

    pm.set_confirm_fn(lambda _t, _a: True)
    assert pm.authorize(tool, {}).allowed is True
