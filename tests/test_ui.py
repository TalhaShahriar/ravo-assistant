"""Unit tests for Phase 15 PySide6 desktop UI helpers (headless-safe)."""

from __future__ import annotations

from ravo.ui.widgets import DARK_HUD_QSS, build_confirmation_text


def test_dark_hud_stylesheet_and_confirmation_text() -> None:
    assert "#0b1117" in DARK_HUD_QSS
    assert "#00d4ff" in DARK_HUD_QSS

    text = build_confirmation_text("system_power", "high", {"action": "shutdown"})
    assert "HIGH-risk tool" in text
    assert "system_power" in text
    assert "shutdown" in text
