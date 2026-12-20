"""On-demand screen understanding (UIA -> OCR -> optional local vision)."""

from __future__ import annotations

import base64
import io
from collections.abc import Callable
from typing import Any

from pydantic import Field

from ravo.core.config import LLMConfig, VisionConfig
from ravo.tools.registry import RiskLevel, StrictToolArgs, ToolDefinition, ToolRegistry
from ravo.vision.capture import ScreenCaptureError, capture_screen_in_memory
from ravo.vision.ocr import OCRError, extract_ocr_text, extract_uia_text


class ScreenAnalyzer:
    """Analyzes the current screen on demand without retaining screenshots."""

    def __init__(
        self,
        vision_config: VisionConfig,
        llm_config: LLMConfig,
        *,
        indicator_fn: Callable[[str], None] | None = None,
    ) -> None:
        self.vision_config = vision_config
        self.llm_config = llm_config
        self._indicator_fn = indicator_fn

    def inspect(
        self, *, mode: str = "auto", prompt: str = "Describe what is on screen."
    ) -> dict[str, Any]:
        """Inspect screen on demand: UIA -> OCR -> optional local vision."""
        if self._indicator_fn is not None:
            self._indicator_fn("[Screen capture active: in-memory only, not saved]")

        if mode in ("auto", "uia"):
            uia = extract_uia_text(max_chars=self.vision_config.max_chars)
            if uia["content"] and (mode == "uia" or len(uia["content"]) >= 40):
                return {
                    "method": "uia",
                    "window_title": uia["window_title"],
                    "retained_screenshot": False,
                    "untrusted_screen_content": True,
                    "content": uia["content"],
                }

        # Capture in memory for OCR or optional vision
        try:
            image = capture_screen_in_memory(self.vision_config.monitor_index)
        except ScreenCaptureError as exc:
            return {
                "method": "none",
                "retained_screenshot": False,
                "untrusted_screen_content": True,
                "error": str(exc),
                "content": "",
            }

        if mode in ("auto", "ocr"):
            try:
                ocr_text = extract_ocr_text(
                    image,
                    tesseract_cmd=self.vision_config.tesseract_cmd,
                    max_chars=self.vision_config.max_chars,
                )
                if ocr_text or mode == "ocr":
                    return {
                        "method": "ocr",
                        "retained_screenshot": False,
                        "untrusted_screen_content": True,
                        "content": ocr_text,
                    }
            except OCRError as exc:
                if mode == "ocr":
                    return {
                        "method": "ocr",
                        "retained_screenshot": False,
                        "untrusted_screen_content": True,
                        "error": str(exc),
                        "content": "",
                    }

        if mode in ("auto", "vision") and self.vision_config.vision_model:
            vision_text = self._analyze_with_local_vision(image, prompt)
            return {
                "method": "vision",
                "model": self.vision_config.vision_model,
                "retained_screenshot": False,
                "untrusted_screen_content": True,
                "content": vision_text[: self.vision_config.max_chars],
            }

        return {
            "method": "uia_empty",
            "retained_screenshot": False,
            "untrusted_screen_content": True,
            "content": "No readable UIA text found and OCR/vision is not configured.",
        }

    def _analyze_with_local_vision(self, image: Any, prompt: str) -> str:
        import ollama

        buf = io.BytesIO()
        image.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        client = ollama.Client(
            host=self.llm_config.base_url,
            timeout=self.llm_config.timeout_seconds,
        )
        # Unload text model before loading vision model to respect limited RAM.
        try:
            client.generate(model=self.llm_config.model, prompt="", keep_alive=0)
        except Exception:
            pass

        resp = client.chat(
            model=str(self.vision_config.vision_model),
            messages=[{"role": "user", "content": prompt, "images": [b64]}],
            stream=False,
            keep_alive="1m",
        )
        msg = getattr(resp, "message", None)
        return str(getattr(msg, "content", "") or "").strip()


class InspectScreenArgs(StrictToolArgs):
    mode: str = Field(default="auto", pattern="^(auto|uia|ocr|vision)$")
    prompt: str = Field(default="Summarize visible screen content.", min_length=1, max_length=200)


def register_vision_tools(registry: ToolRegistry, analyzer: ScreenAnalyzer) -> None:
    """Register the on-demand `inspect_screen` tool."""
    registry.register(
        ToolDefinition(
            name="inspect_screen",
            description=(
                "Inspect the current screen on demand using UIA, OCR, or optional local vision "
                "(in-memory only; screenshots are never saved)."
            ),
            args_schema=InspectScreenArgs,
            handler=lambda args: analyzer.inspect(mode=args.mode, prompt=args.prompt),
            timeout_seconds=15.0,
            risk_level=RiskLevel.LOW,
        )
    )
