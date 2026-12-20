"""Mocked unit tests for Phase 12 on-demand screen awareness (UIA, OCR, vision)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image

from ravo.core.config import LLMConfig, VisionConfig
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import ToolRegistry
from ravo.vision.analyzer import ScreenAnalyzer, register_vision_tools
from ravo.vision.capture import capture_screen_in_memory
from ravo.vision.ocr import OCRError


def test_capture_screen_in_memory_returns_pil_image() -> None:
    fake_shot = SimpleNamespace(size=(4, 4), bgra=b"\x00\x00\x00\xff" * 16)
    fake_sct = MagicMock()
    mon = {"left": 0, "top": 0, "width": 4, "height": 4}
    fake_sct.monitors = [mon, mon]
    fake_sct.grab.return_value = fake_shot

    with patch("ravo.vision.capture.mss.mss") as mock_mss:
        mock_mss.return_value.__enter__.return_value = fake_sct
        img = capture_screen_in_memory(1)

    assert isinstance(img, Image.Image)
    assert img.size == (4, 4)


def test_analyzer_prefers_uia_then_ocr_with_no_retained_screenshots() -> None:
    indicators: list[str] = []
    analyzer = ScreenAnalyzer(
        VisionConfig(),
        LLMConfig(),
        indicator_fn=lambda msg: indicators.append(msg),
    )
    registry = ToolRegistry()
    register_vision_tools(registry, analyzer)
    executor = ToolExecutor(registry)

    # 1. UIA succeeds -> OCR / capture not called
    with (
        patch(
            "ravo.vision.analyzer.extract_uia_text",
            return_value={
                "window_title": "VS Code",
                "content": "Window: VS Code\nmain.py\nAll tests passing in terminal.",
                "truncated": False,
            },
        ),
        patch("ravo.vision.analyzer.capture_screen_in_memory") as mock_cap,
    ):
        res_uia = executor.execute("inspect_screen", {"mode": "auto"})

    assert res_uia.ok is True
    assert res_uia.data["method"] == "uia"
    assert res_uia.data["retained_screenshot"] is False
    assert res_uia.data["untrusted_screen_content"] is True
    mock_cap.assert_not_called()
    assert len(indicators) == 1

    # 2. UIA empty -> falls back to in-memory capture + OCR
    fake_img = Image.new("RGB", (8, 8))
    with (
        patch(
            "ravo.vision.analyzer.extract_uia_text",
            return_value={"window_title": "", "content": "", "truncated": False},
        ),
        patch("ravo.vision.analyzer.capture_screen_in_memory", return_value=fake_img),
        patch("ravo.vision.analyzer.extract_ocr_text", return_value="Detected OCR text"),
    ):
        res_ocr = executor.execute("inspect_screen", {"mode": "auto"})

    assert res_ocr.ok is True
    assert res_ocr.data["method"] == "ocr"
    assert res_ocr.data["retained_screenshot"] is False
    assert res_ocr.data["content"] == "Detected OCR text"

    # 3. Missing Tesseract binary handled gracefully
    with (
        patch(
            "ravo.vision.analyzer.extract_uia_text",
            return_value={"window_title": "", "content": "", "truncated": False},
        ),
        patch("ravo.vision.analyzer.capture_screen_in_memory", return_value=fake_img),
        patch("ravo.vision.analyzer.extract_ocr_text", side_effect=OCRError("no tesseract")),
    ):
        res_missing = executor.execute("inspect_screen", {"mode": "ocr"})

    assert res_missing.ok is True
    assert "no tesseract" in res_missing.data["error"]
    assert res_missing.data["retained_screenshot"] is False
