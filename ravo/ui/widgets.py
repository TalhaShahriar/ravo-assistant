"""Reusable dark HUD widgets and confirmation dialog for Ravo."""

from __future__ import annotations

from typing import Any

DARK_HUD_QSS = """
QMainWindow, QWidget {
    background-color: #080e16;
    color: #e2e8f0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QFrame#infoCard {
    background-color: #111c28;
    border: 1px solid #1e3142;
    border-radius: 10px;
}
QLabel#cardTitle {
    color: #64748b;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1px;
}
QLabel#cardValue {
    color: #22d3ee;
    font-size: 13px;
    font-weight: 600;
}
QLabel#subtitleLabel {
    color: #22d3ee;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1.5px;
}
QLabel#localBadge {
    color: #34d399;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1px;
}
QLabel#statusLabel {
    color: #22d3ee;
    font-size: 18px;
    font-weight: 600;
    letter-spacing: 6px;
}
QLabel#replyLine {
    color: #e2e8f0;
    font-size: 13px;
}
QTextEdit, QPlainTextEdit, QLineEdit {
    background-color: #0d1620;
    border: 1px solid #1e3142;
    border-radius: 8px;
    padding: 8px 10px;
    color: #e2e8f0;
}
QLineEdit:focus {
    border: 1px solid #22d3ee;
}
QPushButton {
    background-color: #111c28;
    border: 1px solid #1e3142;
    border-radius: 8px;
    padding: 6px 14px;
    color: #cbd5e1;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #18293a;
    border-color: #22d3ee;
    color: #ffffff;
}
QPushButton#statePill {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 12px;
    padding: 4px 12px;
    color: #94a3b8;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#statePill:checked {
    background-color: #1f2937;
    border: 1px solid #334155;
    color: #ffffff;
}
QPushButton#statePill:hover {
    color: #e2e8f0;
}
QPushButton#sendBtn {
    background-color: #0e3a4a;
    border: 1px solid #22d3ee;
    color: #e0f7fa;
}
QPushButton#sendBtn:hover {
    background-color: #134e63;
}
"""


def create_arc_visualizer(parent: Any = None) -> Any:
    """Create the animated circular R.A.V.O. HUD visualizer widget using QPainter."""
    import math

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
    from PySide6.QtWidgets import QWidget

    class ArcVisualizer(QWidget):
        def __init__(self, p: Any = None) -> None:
            super().__init__(p)
            self._state = "IDLE"
            self._phase = 0.0
            self.setMinimumSize(320, 320)
            self._timer = QTimer(self)
            self._timer.timeout.connect(self._tick)
            self._timer.start(33)  # ~30 FPS, very light on CPU

        def set_state(self, state: str) -> None:
            self._state = state.upper()
            self.update()

        def stop_animation(self) -> None:
            self._timer.stop()

        def _tick(self) -> None:
            speed = {
                "IDLE": 0.04,
                "LISTENING": 0.14,
                "THINKING": 0.18,
                "EXECUTING": 0.20,
                "SPEAKING": 0.16,
                "MUTED": 0.01,
                "ERROR": 0.08,
            }.get(self._state, 0.04)
            self._phase += speed
            self.update()

        def paintEvent(self, _event: Any) -> None:  # noqa: N802
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            w = self.width()
            h = self.height()
            cx = w / 2.0
            cy = h / 2.0
            base_r = min(w, h) * 0.44

            accent = QColor("#22d3ee")
            if self._state == "ERROR":
                accent = QColor("#f87171")
            elif self._state == "MUTED":
                accent = QColor("#64748b")
            elif self._state == "EXECUTING":
                accent = QColor("#34d399")

            # Subtle radial cyan glow
            grad = QRadialGradient(cx, cy, base_r * 1.15)
            glow_center = QColor(accent)
            glow_center.setAlpha(68 if self._state in ("LISTENING", "SPEAKING", "THINKING") else 48)
            glow_mid = QColor(accent)
            glow_mid.setAlpha(18)
            grad.setColorAt(0.0, glow_center)
            grad.setColorAt(0.55, glow_mid)
            grad.setColorAt(1.0, QColor(8, 14, 22, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
            painter.drawEllipse(
                int(cx - base_r * 1.15),
                int(cy - base_r * 1.15),
                int(base_r * 2.3),
                int(base_r * 2.3),
            )

            # Outer segmented thin arcs
            outer_r = base_r * 0.98
            outer_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 110), 1.5)
            painter.setPen(outer_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            angle_offset = (self._phase * 14.0) % 360.0
            for start in (25, 115, 205, 295):
                painter.drawArc(
                    int(cx - outer_r),
                    int(cy - outer_r),
                    int(outer_r * 2),
                    int(outer_r * 2),
                    int((start + angle_offset) * 16),
                    int(58 * 16),
                )

            # Radial tick ring
            tick_outer = base_r * 0.89
            tick_inner = base_r * 0.82
            tick_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 160), 1.6)
            painter.setPen(tick_pen)
            rot = self._phase * 0.25 if self._state in ("THINKING", "EXECUTING") else 0.0
            for i in range(48):
                theta = (2.0 * math.pi * i / 48.0) + rot
                inner = tick_inner if i % 4 == 0 else tick_inner + (tick_outer - tick_inner) * 0.35
                x1 = cx + math.cos(theta) * inner
                y1 = cy + math.sin(theta) * inner
                x2 = cx + math.cos(theta) * tick_outer
                y2 = cy + math.sin(theta) * tick_outer
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))

            # Dashed inner orbit ring
            dash_r = base_r * 0.72
            dash_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 145), 1.4)
            dash_pen.setDashPattern([4, 6])
            painter.setPen(dash_pen)
            painter.drawEllipse(
                int(cx - dash_r),
                int(cy - dash_r),
                int(dash_r * 2),
                int(dash_r * 2),
            )

            # Main glowing inner circle
            core_r = base_r * 0.52
            core_glow = QPen(QColor(accent.red(), accent.green(), accent.blue(), 55), 8.0)
            painter.setPen(core_glow)
            painter.drawEllipse(
                int(cx - core_r),
                int(cy - core_r),
                int(core_r * 2),
                int(core_r * 2),
            )
            core_pen = QPen(accent, 3.0)
            painter.setPen(core_pen)
            painter.drawEllipse(
                int(cx - core_r),
                int(cy - core_r),
                int(core_r * 2),
                int(core_r * 2),
            )

            # Center waveform bars
            num_bars = 17
            bar_span = core_r * 1.28
            step = bar_span / (num_bars - 1)
            start_x = cx - bar_span / 2.0
            amp_scale = {
                "IDLE": 0.32,
                "LISTENING": 0.95,
                "THINKING": 0.65,
                "EXECUTING": 0.85,
                "SPEAKING": 0.92,
                "MUTED": 0.12,
                "ERROR": 0.45,
            }.get(self._state, 0.32)

            bar_color = QColor("#e0f7fa") if self._state != "ERROR" else QColor("#fecaca")
            bar_pen = QPen(bar_color, 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(bar_pen)
            for i in range(num_bars):
                envelope = math.sin(math.pi * i / (num_bars - 1))
                wave = abs(math.sin(self._phase * 1.8 + i * 0.65))
                bar_h = max(3.0, core_r * 0.48 * envelope * (0.25 + 0.75 * wave) * amp_scale)
                bx = start_x + i * step
                painter.drawLine(int(bx), int(cy - bar_h / 2.0), int(bx), int(cy + bar_h / 2.0))

    return ArcVisualizer(parent)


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
