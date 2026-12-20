"""Reusable dark HUD widgets and confirmation dialog for Ravo."""

from __future__ import annotations

from typing import Any

DARK_HUD_QSS = """
QMainWindow, QWidget {
    background-color: #0b1117;
    color: #e2e8f0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QTextEdit, QPlainTextEdit, QLineEdit {
    background-color: #111b24;
    border: 1px solid #1f3344;
    border-radius: 6px;
    padding: 8px;
    color: #e2e8f0;
}
QLineEdit:focus {
    border: 1px solid #00d4ff;
}
QPushButton {
    background-color: #132230;
    border: 1px solid #00a3cc;
    border-radius: 6px;
    padding: 6px 14px;
    color: #e2e8f0;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #193145;
    border-color: #00d4ff;
}
QLabel#statusPill {
    background-color: #111b24;
    border: 1px solid #00a3cc;
    border-radius: 10px;
    padding: 3px 10px;
    color: #00d4ff;
    font-size: 11px;
    font-weight: 600;
}
"""


def build_confirmation_text(tool_name: str, risk_level: str, args: dict[str, Any]) -> str:
    """Format a clear, human-readable confirmation prompt for sensitive tool actions."""
    return (
        f"Ravo requests permission to run a {risk_level.upper()}-risk tool:\n\n"
        f"Tool: {tool_name}\n"
        f"Arguments: {args}\n\n"
        "Allow this action?"
    )


def request_gui_confirmation(
    parent: Any, tool_name: str, risk_level: str, args: dict[str, Any]
) -> bool:
    """Show a modal PySide6 confirmation dialog bound to the exact tool arguments."""
    from PySide6.QtWidgets import QMessageBox

    msg = build_confirmation_text(tool_name, risk_level, args)
    reply = QMessageBox.question(
        parent,
        "Ravo — Permission Required",
        msg,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return reply == QMessageBox.StandardButton.Yes
