"""On-demand in-memory screen capture for Ravo (no screenshot retention)."""

from __future__ import annotations

import mss
from PIL import Image


class ScreenCaptureError(RuntimeError):
    """Raised when in-memory screen capture fails."""


def capture_screen_in_memory(monitor_index: int = 1) -> Image.Image:
    """Capture the requested monitor into an in-memory PIL Image (never saved to disk)."""
    try:
        with mss.mss() as sct:
            monitors = sct.monitors
            idx = monitor_index if 0 <= monitor_index < len(monitors) else 1
            shot = sct.grab(monitors[idx])
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    except Exception as exc:
        raise ScreenCaptureError(f"In-memory screen capture failed: {exc}") from exc
