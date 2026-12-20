"""Dedicated-profile Playwright Chromium browser automation for Ravo."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field

from ravo.core.config import BrowserConfig
from ravo.tools.registry import (
    EmptyToolArgs,
    RiskLevel,
    StrictToolArgs,
    ToolDefinition,
    ToolRegistry,
)
from ravo.tools.web import validate_public_http_url


class BrowserError(RuntimeError):
    """Raised when dedicated browser navigation or interaction fails."""


class BrowserSession:
    """Manages a dedicated Playwright Chromium persistent context."""

    def __init__(
        self,
        config: BrowserConfig,
        *,
        context: Any | None = None,
        resolve_dns: bool = True,
    ) -> None:
        self.config = config
        self._playwright: Any | None = None
        self._context: Any | None = context
        self._page: Any | None = None
        self._resolve_dns = resolve_dns

    @property
    def profile_path(self) -> Path:
        """Resolved dedicated browser profile directory."""
        return Path(self.config.profile_dir).expanduser().resolve()

    def _ensure_page(self) -> Any:
        if self._page is not None:
            return self._page

        if self._context is None:
            try:
                from playwright.sync_api import sync_playwright

                self.profile_path.mkdir(parents=True, exist_ok=True)
                self._playwright = sync_playwright().start()
                self._context = self._playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self.profile_path),
                    headless=self.config.headless,
                )
            except Exception as exc:
                raise BrowserError(f"Failed to launch dedicated Chromium profile: {exc}") from exc

        pages = getattr(self._context, "pages", None) or []
        self._page = pages[0] if pages else self._context.new_page()
        return self._page

    def navigate(self, url: str) -> dict[str, Any]:
        """Validate target URL, navigate in dedicated profile, and verify result."""
        validated_url = validate_public_http_url(url, resolve_dns=self._resolve_dns)
        page = self._ensure_page()
        page.goto(validated_url, wait_until="domcontentloaded", timeout=self.config.timeout_ms)
        final_url = str(getattr(page, "url", validated_url))
        # Re-validate final URL after any browser-side redirects.
        validate_public_http_url(final_url, resolve_dns=self._resolve_dns)
        title = str(page.title() or "").strip()
        text = self._extract_bounded_text(page)
        return {
            "url": final_url,
            "title": title,
            "profile_dir": str(self.profile_path),
            "untrusted_external_content": True,
            "content": text,
        }

    def read_current_page(self) -> dict[str, Any]:
        """Return verified URL, title, and bounded text of the active page."""
        page = self._ensure_page()
        current_url = str(getattr(page, "url", "about:blank"))
        title = str(page.title() or "").strip()
        text = self._extract_bounded_text(page)
        return {
            "url": current_url,
            "title": title,
            "untrusted_external_content": True,
            "content": text,
        }

    def click(self, selector: str) -> dict[str, Any]:
        """Click an element matching `selector` on the active page."""
        page = self._ensure_page()
        locator = page.locator(selector).first
        locator.wait_for(state="visible", timeout=self.config.timeout_ms)
        locator.click(timeout=self.config.timeout_ms)
        return {
            "clicked": selector,
            "url": str(getattr(page, "url", "")),
            "title": str(page.title() or "").strip(),
        }

    def fill(self, selector: str, value: str) -> dict[str, Any]:
        """Fill an input element matching `selector` (confirmation-gated)."""
        page = self._ensure_page()
        locator = page.locator(selector).first
        locator.wait_for(state="visible", timeout=self.config.timeout_ms)
        locator.fill(value, timeout=self.config.timeout_ms)
        return {
            "filled": selector,
            "length": len(value),
            "url": str(getattr(page, "url", "")),
        }

    def _extract_bounded_text(self, page: Any) -> str:
        try:
            body_text = str(page.inner_text("body") or "")
        except Exception:
            body_text = ""
        return body_text.strip()[: self.config.max_page_chars]

    def close(self) -> None:
        """Close the dedicated browser context and Playwright runtime."""
        if self._context is not None:
            try:
                self._context.close()
            except Exception:
                pass
            self._context = None
            self._page = None
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:
                pass
            self._playwright = None


class NavigateArgs(StrictToolArgs):
    url: str = Field(min_length=8, max_length=500)


class SelectorArgs(StrictToolArgs):
    selector: str = Field(min_length=1, max_length=200)


class FillArgs(StrictToolArgs):
    selector: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=1000)


def register_browser_tools(registry: ToolRegistry, session: BrowserSession) -> None:
    """Register dedicated-profile browser navigation and confirmation-gated interaction tools."""
    for tool in (
        ToolDefinition(
            name="browser_navigate",
            description="Navigate to a public HTTP/HTTPS URL in Ravo's dedicated browser profile.",
            args_schema=NavigateArgs,
            handler=lambda args: session.navigate(args.url),
            timeout_seconds=20.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="browser_read_page",
            description="Read title, URL, and bounded text from the current browser tab.",
            args_schema=EmptyToolArgs,
            handler=lambda _args: session.read_current_page(),
            timeout_seconds=10.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="browser_click",
            description="Click an element on the active browser page (requires confirmation).",
            args_schema=SelectorArgs,
            handler=lambda args: session.click(args.selector),
            timeout_seconds=15.0,
            risk_level=RiskLevel.MEDIUM,
            requires_confirmation=True,
        ),
        ToolDefinition(
            name="browser_fill",
            description="Fill text into a form input on the active page (requires confirmation).",
            args_schema=FillArgs,
            handler=lambda args: session.fill(args.selector, args.value),
            timeout_seconds=15.0,
            risk_level=RiskLevel.HIGH,
            requires_confirmation=True,
        ),
    ):
        registry.register(tool)
