"""Main PySide6 dark HUD desktop window for Ravo."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ravo.ui.tray import create_system_tray
from ravo.ui.widgets import DARK_HUD_QSS


def launch_desktop_ui(
    *,
    assistant_name: str = "Ravo",
    on_send_message: Callable[[str], str],
    on_toggle_mute: Callable[[], bool] | None = None,
    on_close: Callable[[], None] | None = None,
) -> int:
    """Launch the responsive PySide6 desktop window with worker thread and tray icon."""
    from PySide6.QtCore import QObject, QThread, Signal
    from PySide6.QtWidgets import (
        QApplication,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QPushButton,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )

    class _Worker(QObject):
        finished = Signal(str)
        failed = Signal(str)

        def __init__(self, text: str) -> None:
            super().__init__()
            self._text = text

        def run(self) -> None:
            try:
                reply = on_send_message(self._text)
                self.finished.emit(reply)
            except Exception as exc:
                self.failed.emit(str(exc))

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(DARK_HUD_QSS)

    window = QMainWindow()
    window.setWindowTitle(f"{assistant_name} — Local AI Assistant")
    window.resize(780, 540)

    central = QWidget()
    layout = QVBoxLayout(central)

    header = QHBoxLayout()
    title = QLabel(f"<b>{assistant_name}</b>")
    title.setStyleSheet("font-size: 16px; color: #00d4ff;")
    status_pill = QLabel("MIC: IDLE")
    status_pill.setObjectName("statusPill")
    header.addWidget(title)
    header.addStretch(1)
    header.addWidget(status_pill)
    layout.addLayout(header)

    chat_view = QTextEdit()
    chat_view.setReadOnly(True)
    layout.addWidget(chat_view, stretch=1)

    input_row = QHBoxLayout()
    input_box = QLineEdit()
    input_box.setPlaceholderText(f"Message {assistant_name}...")
    send_btn = QPushButton("Send")
    mute_btn = QPushButton("Mute")
    input_row.addWidget(input_box, stretch=1)
    input_row.addWidget(send_btn)
    input_row.addWidget(mute_btn)
    layout.addLayout(input_row)

    window.setCentralWidget(central)
    active_refs: dict[str, Any] = {}

    def _toggle_mute() -> None:
        if on_toggle_mute is not None:
            muted = on_toggle_mute()
            status_pill.setText("MIC: MUTED" if muted else "MIC: IDLE")
            mute_btn.setText("Unmute" if muted else "Mute")

    def _send() -> None:
        text = input_box.text().strip()
        if not text:
            return
        input_box.clear()
        send_btn.setEnabled(False)
        status_pill.setText("STATE: THINKING")
        chat_view.append(f"<b>You:</b> {text}")

        thread = QThread(window)
        worker = _Worker(text)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)

        def _on_done(reply: str) -> None:
            chat_view.append(f"<b>{assistant_name}:</b> {reply}")
            status_pill.setText("MIC: IDLE")
            send_btn.setEnabled(True)
            thread.quit()

        def _on_err(err: str) -> None:
            chat_view.append(f"<span style='color:#ff6b6b;'><b>Error:</b> {err}</span>")
            status_pill.setText("STATE: ERROR")
            send_btn.setEnabled(True)
            thread.quit()

        worker.finished.connect(_on_done)
        worker.failed.connect(_on_err)
        active_refs["thread"] = thread
        active_refs["worker"] = worker
        thread.start()

    send_btn.clicked.connect(_send)
    input_box.returnPressed.connect(_send)
    mute_btn.clicked.connect(_toggle_mute)

    tray = create_system_tray(
        app,
        on_show=lambda: (window.showNormal(), window.activateWindow()),
        on_toggle_mute=_toggle_mute,
        on_quit=app.quit,
    )
    tray.show()
    window.show()
    try:
        return int(app.exec())
    finally:
        if on_close is not None:
            on_close()
