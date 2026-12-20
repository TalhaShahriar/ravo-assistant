"""Windows UI Automation (UIA) and optional Tesseract OCR extraction for Ravo."""

from __future__ import annotations

from typing import Any

from PIL import Image


class OCRError(RuntimeError):
    """Raised when Tesseract OCR is unavailable or fails."""


def extract_uia_text(*, max_elements: int = 80, max_chars: int = 4000) -> dict[str, Any]:
    """Extract visible text from the active foreground window using Windows UI Automation."""
    try:
        from pywinauto import Desktop

        win = Desktop(backend="uia").top_window()
        title = str(win.window_text() or "").strip()
        texts: list[str] = []
        if title:
            texts.append(f"Window: {title}")

        for elem in win.descendants()[:max_elements]:
            try:
                txt = str(elem.window_text() or "").strip()
            except Exception:
                continue
            if txt and txt not in texts:
                texts.append(txt)
            if sum(len(t) for t in texts) >= max_chars:
                break

        joined = "\n".join(texts).strip()
        return {
            "window_title": title,
            "content": joined[:max_chars],
            "truncated": len(joined) > max_chars,
        }
    except Exception:
        return {"window_title": "", "content": "", "truncated": False}


def extract_ocr_text(
    image: Image.Image,
    *,
    tesseract_cmd: str | None = None,
    max_chars: int = 4000,
) -> str:
    """Run local Tesseract OCR on an in-memory PIL Image."""
    try:
        import shutil
        from pathlib import Path

        import pytesseract

        if tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
        elif shutil.which("tesseract") is None:
            for candidate in (
                Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
                Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
            ):
                if candidate.exists():
                    pytesseract.pytesseract.tesseract_cmd = str(candidate)
                    break
        raw = str(pytesseract.image_to_string(image) or "").strip()
        return raw[:max_chars]
    except Exception as exc:
        raise OCRError(f"Tesseract OCR unavailable or failed: {exc}") from exc
