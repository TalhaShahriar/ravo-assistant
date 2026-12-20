"""Main PySide6 dark HUD desktop window for Ravo."""

from __future__ import annotations

import html
from collections.abc import Callable
from threading import Event
from typing import Any

from ravo.core.paths import get_data_dir
from ravo.ui.tray import create_system_tray
from ravo.ui.widgets import DARK_HUD_QSS, create_arc_visualizer, request_gui_confirmation


def format_chat_line(sender: str, body: str) -> str:
    """Escape sender and message text safely for display in a Qt rich-text view."""
    safe_sender = html.escape(sender)
    safe_body = html.escape(body).replace("\n", "<br>")
    return f"<b>{safe_sender}:</b> {safe_body}"


def _format_hud_title(name: str) -> str:
    cleaned = name.strip().upper()
    if len(cleaned) <= 6 and cleaned.isalpha():
        return ".".join(cleaned) + "."
    return cleaned


def launch_desktop_ui(
    *,
    assistant_name: str = "Ravo",
    engine_label: str = "Qwen3 1.7B",
    voice_label: str = "Kokoro",
    mode_label: str = "Offline",
    on_send_message: Callable[[str], str],
    on_toggle_mute: Callable[[], bool] | None = None,
    on_voice_capture: Callable[[Event], str] | None = None,
    on_speak: Callable[[str], None] | None = None,
    on_stop_speak: Callable[[], None] | None = None,
    on_close: Callable[[], None] | None = None,
    on_ready: Callable[
        [Callable[[Any, dict[str, Any]], bool], Callable[[str], None]], None
    ]
    | None = None,
) -> int:
    """Launch the responsive R.A.V.O. dark HUD desktop window with tray icon."""
    from PySide6.QtCore import QLockFile, QObject, Qt, QThread, Signal
    from PySide6.QtWidgets import (
        QApplication,
        QButtonGroup,
        QFrame,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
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

    class _UiBridge(QObject):
        confirm_requested = Signal(str, str, object, object, object)
        notification_received = Signal(str)
        state_changed = Signal(str)
        status_text_changed = Signal(str)

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(DARK_HUD_QSS)

    data_dir = get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    lock_file = QLockFile(str(data_dir / "ravo-gui.lock"))
    lock_file.setStaleLockTime(30_000)
    if not lock_file.tryLock(100):
        QMessageBox.information(
            None,
            f"{assistant_name} — Already Running",
            f"Another instance of {assistant_name} GUI is already running.",
        )
        return 0

    active_refs: dict[str, Any] = {}
    visualizer_holder: dict[str, Any] = {}

    class _HudWindow(QMainWindow):
        def closeEvent(self, event: Any) -> None:  # noqa: N802
            stop_ev = active_refs.get("voice_stop")
            if stop_ev is not None:
                stop_ev.set()
            if on_stop_speak is not None:
                try:
                    on_stop_speak()
                except Exception:
                    pass
            vis = visualizer_holder.get("vis")
            if vis is not None:
                vis.stop_animation()
            thread = active_refs.get("thread")
            if thread is not None and thread.isRunning():
                thread.quit()
                thread.wait(2000)
            super().closeEvent(event)

    window = _HudWindow()
    window.setWindowTitle(_format_hud_title(assistant_name))
    window.resize(740, 760)
    window.setMinimumSize(560, 620)

    central = QWidget()
    root = QVBoxLayout(central)
    root.setContentsMargins(24, 18, 24, 18)
    root.setSpacing(10)

    # Top header bar
    top_bar = QHBoxLayout()
    title_col = QVBoxLayout()
    title_col.setSpacing(2)
    title_lbl = QLabel(f"<b>{html.escape(_format_hud_title(assistant_name))}</b>")
    title_lbl.setStyleSheet("font-size: 16px; color: #f1f5f9; letter-spacing: 1px;")
    subtitle_lbl = QLabel("PERSONAL INTELLIGENCE SYSTEM")
    subtitle_lbl.setObjectName("subtitleLabel")
    title_col.addWidget(title_lbl)
    title_col.addWidget(subtitle_lbl)
    top_bar.addLayout(title_col)
    top_bar.addStretch(1)
    local_badge = QLabel("● LOCAL MODE")
    local_badge.setObjectName("localBadge")
    local_badge.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    top_bar.addWidget(local_badge)
    root.addLayout(top_bar)

    # Centerpiece animated Arc HUD visualizer
    visualizer = create_arc_visualizer(central)
    visualizer_holder["vis"] = visualizer
    root.addWidget(visualizer, stretch=1, alignment=Qt.AlignmentFlag.AlignCenter)

    # State label + live response line
    state_label = QLabel("IDLE")
    state_label.setObjectName("statusLabel")
    state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    root.addWidget(state_label)

    reply_line = QLabel("At your service, Sir.")
    reply_line.setObjectName("replyLine")
    reply_line.setAlignment(Qt.AlignmentFlag.AlignCenter)
    reply_line.setWordWrap(True)
    root.addWidget(reply_line)

    root.addSpacing(4)

    # Three compact status cards (ENGINE / VOICE / MODE)
    cards_row = QHBoxLayout()
    cards_row.setSpacing(12)

    def _make_card(label: str, value: str) -> QFrame:
        card = QFrame()
        card.setObjectName("infoCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(2)
        t = QLabel(label)
        t.setObjectName("cardTitle")
        val = QLabel(value)
        val.setObjectName("cardValue")
        v.addWidget(t)
        v.addWidget(val)
        return card

    cards_row.addWidget(_make_card("ENGINE", engine_label))
    cards_row.addWidget(_make_card("VOICE", voice_label))
    cards_row.addWidget(_make_card("MODE", mode_label))
    root.addLayout(cards_row)

    # Interactive state preview pills + chat log toggle
    pills_row = QHBoxLayout()
    pills_row.setSpacing(6)
    pill_group = QButtonGroup(window)
    pill_group.setExclusive(True)
    pill_buttons: dict[str, QPushButton] = {}

    def _set_hud_state(state_name: str) -> None:
        upper = state_name.upper()
        state_label.setText(upper)
        visualizer.set_state(upper)
        btn = pill_buttons.get(upper)
        if btn is not None:
            btn.setChecked(True)

    for label in ("Idle", "Listening", "Thinking", "Speaking"):
        btn = QPushButton(label)
        btn.setObjectName("statePill")
        btn.setCheckable(True)
        if label == "Idle":
            btn.setChecked(True)
        btn.clicked.connect(lambda _checked=False, s=label: _set_hud_state(s))
        pill_group.addButton(btn)
        pill_buttons[label.upper()] = btn
        pills_row.addWidget(btn)

    pills_row.addStretch(1)
    log_toggle = QPushButton("Chat Log")
    log_toggle.setObjectName("statePill")
    log_toggle.setCheckable(True)
    pills_row.addWidget(log_toggle)
    root.addLayout(pills_row)

    # Collapsible chat history drawer
    chat_view = QTextEdit()
    chat_view.setReadOnly(True)
    chat_view.setMinimumHeight(110)
    chat_view.setMaximumHeight(180)
    chat_view.setVisible(False)
    root.addWidget(chat_view)
    log_toggle.toggled.connect(chat_view.setVisible)

    # Sleek message input row
    input_row = QHBoxLayout()
    input_row.setSpacing(8)
    input_box = QLineEdit()
    input_box.setPlaceholderText(f"Message {assistant_name}...")
    mic_btn = QPushButton("Mic")
    mic_btn.setObjectName("sendBtn")
    mic_btn.setVisible(on_voice_capture is not None)
    send_btn = QPushButton("Send")
    send_btn.setObjectName("sendBtn")
    mute_btn = QPushButton("Mute")
    input_row.addWidget(input_box, stretch=1)
    input_row.addWidget(mic_btn)
    input_row.addWidget(send_btn)
    input_row.addWidget(mute_btn)
    root.addLayout(input_row)

    window.setCentralWidget(central)
    bridge = _UiBridge(window)

    def _handle_confirm_on_gui(
        tool_name: str,
        risk_level: str,
        args: dict[str, Any],
        result_box: dict[str, bool],
        done_event: Event,
    ) -> None:
        try:
            result_box["approved"] = request_gui_confirmation(
                window, tool_name, risk_level, args
            )
        except Exception:
            result_box["approved"] = False
        finally:
            done_event.set()

    def _confirm_from_worker(tool: Any, args: dict[str, Any]) -> bool:
        done = Event()
        result_box: dict[str, bool] = {"approved": False}
        risk = tool.risk_level.value if hasattr(tool.risk_level, "value") else str(tool.risk_level)
        bridge.confirm_requested.emit(str(tool.name), risk, dict(args), result_box, done)
        if not done.wait(timeout=120.0):
            return False
        return bool(result_box.get("approved", False))

    bridge.confirm_requested.connect(_handle_confirm_on_gui)
    bridge.state_changed.connect(_set_hud_state)
    bridge.status_text_changed.connect(reply_line.setText)

    tts_muted = {"muted": False}

    def _toggle_mute() -> None:
        if on_toggle_mute is not None:
            muted = on_toggle_mute()
        else:
            tts_muted["muted"] = not tts_muted["muted"]
            muted = tts_muted["muted"]
        tts_muted["muted"] = muted
        if muted and on_stop_speak is not None:
            on_stop_speak()
        _set_hud_state("MUTED" if muted else "IDLE")
        mute_btn.setText("Unmute" if muted else "Mute")

    def _run_voice_turn() -> None:
        if on_voice_capture is None:
            return
        # If already recording, stop capture so STT proceeds.
        existing_stop: Event | None = active_refs.get("voice_stop")
        if existing_stop is not None:
            existing_stop.set()
            mic_btn.setEnabled(False)
            mic_btn.setText("Mic")
            _set_hud_state("THINKING")
            reply_line.setText("Transcribing...")
            return

        stop_ev = Event()
        active_refs["voice_stop"] = stop_ev
        send_btn.setEnabled(False)
        mic_btn.setText("Stop")
        _set_hud_state("LISTENING")
        reply_line.setText("Listening... click Stop when done.")

        class _VoiceWorker(QObject):
            finished = Signal(str, str)
            failed = Signal(str)

            def run(self) -> None:
                try:
                    transcript = on_voice_capture(stop_ev).strip()
                    if not transcript:
                        self.finished.emit("", "")
                        return
                    bridge.state_changed.emit("THINKING")
                    bridge.status_text_changed.emit("Thinking...")
                    reply = on_send_message(transcript)
                    if on_speak is not None and reply and not tts_muted["muted"]:
                        bridge.state_changed.emit("SPEAKING")
                        bridge.status_text_changed.emit(
                            reply.strip().replace("\n", " ")[:140]
                        )
                        on_speak(reply)
                    self.finished.emit(transcript, reply)
                except Exception as exc:
                    self.failed.emit(str(exc))

        thread = QThread(window)
        worker = _VoiceWorker()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)

        def _on_voice_done(transcript: str, reply: str) -> None:
            active_refs.pop("voice_stop", None)
            mic_btn.setText("Mic")
            mic_btn.setEnabled(True)
            send_btn.setEnabled(True)
            if not transcript:
                reply_line.setText("No speech detected.")
                _set_hud_state("IDLE")
            else:
                chat_view.append(format_chat_line("You (voice)", transcript))
                chat_view.append(format_chat_line(assistant_name, reply))
                preview = reply.strip().replace("\n", " ")
                reply_line.setText(preview[:140] + ("..." if len(preview) > 140 else ""))
                _set_hud_state("IDLE")
            thread.quit()

        def _on_voice_err(err: str) -> None:
            active_refs.pop("voice_stop", None)
            mic_btn.setText("Mic")
            mic_btn.setEnabled(True)
            send_btn.setEnabled(True)
            safe_err = html.escape(err).replace("\n", "<br>")
            chat_view.append(f"<span style='color:#ff6b6b;'><b>Voice error:</b> {safe_err}</span>")
            reply_line.setText(f"Voice error: {err[:120]}")
            _set_hud_state("ERROR")
            thread.quit()

        worker.finished.connect(_on_voice_done)
        worker.failed.connect(_on_voice_err)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        active_refs["thread"] = thread
        active_refs["worker"] = worker
        thread.start()

    def _send() -> None:
        text = input_box.text().strip()
        if not text:
            return
        input_box.clear()
        send_btn.setEnabled(False)
        mic_btn.setEnabled(False)
        _set_hud_state("THINKING")
        reply_line.setText("Processing...")
        chat_view.append(format_chat_line("You", text))

        thread = QThread(window)
        worker = _Worker(text)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)

        def _on_done(reply: str) -> None:
            chat_view.append(format_chat_line(assistant_name, reply))
            preview = reply.strip().replace("\n", " ")
            reply_line.setText(preview[:140] + ("..." if len(preview) > 140 else ""))
            _set_hud_state("IDLE")
            send_btn.setEnabled(True)
            mic_btn.setEnabled(True)
            thread.quit()

        def _on_err(err: str) -> None:
            safe_err = html.escape(err).replace("\n", "<br>")
            chat_view.append(f"<span style='color:#ff6b6b;'><b>Error:</b> {safe_err}</span>")
            reply_line.setText(f"Error: {err[:120]}")
            _set_hud_state("ERROR")
            send_btn.setEnabled(True)
            mic_btn.setEnabled(True)
            thread.quit()

        worker.finished.connect(_on_done)
        worker.failed.connect(_on_err)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        active_refs["thread"] = thread
        active_refs["worker"] = worker
        thread.start()

    mic_btn.clicked.connect(_run_voice_turn)
    send_btn.clicked.connect(_send)
    input_box.returnPressed.connect(_send)
    mute_btn.clicked.connect(_toggle_mute)

    tray = create_system_tray(
        app,
        on_show=lambda: (window.showNormal(), window.activateWindow()),
        on_toggle_mute=_toggle_mute,
        on_quit=app.quit,
    )

    def _show_notification(message: str) -> None:
        chat_view.append(format_chat_line("Reminder", message))
        reply_line.setText(f"Reminder: {message}")
        try:
            tray.showMessage(f"{assistant_name} Reminder", message)
        except Exception:
            pass

    bridge.notification_received.connect(_show_notification)

    if on_ready is not None:
        on_ready(_confirm_from_worker, bridge.notification_received.emit)

    tray.show()
    window.show()
    try:
        return int(app.exec())
    finally:
        lock_file.unlock()
        if on_close is not None:
            on_close()
