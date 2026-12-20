"""System tray controller for Ravo desktop UI."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def create_system_tray(
    app: Any,
    *,
    on_show: Callable[[], None],
    on_toggle_mute: Callable[[], None],
    on_quit: Callable[[], None],
    tooltip: str = "Ravo — Local AI Assistant",
) -> Any:
    """Create a system tray icon with Show, Mute/Unmute, and Quit actions."""
    from PySide6.QtWidgets import QMenu, QStyle, QSystemTrayIcon

    icon = app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip(tooltip)

    menu = QMenu()
    act_show = menu.addAction("Show Ravo")
    act_show.triggered.connect(on_show)
    act_mute = menu.addAction("Toggle Mic Mute")
    act_mute.triggered.connect(on_toggle_mute)
    menu.addSeparator()
    act_quit = menu.addAction("Quit")
    act_quit.triggered.connect(on_quit)

    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: on_show() if reason == QSystemTrayIcon.ActivationReason.Trigger else None
    )
    return tray
