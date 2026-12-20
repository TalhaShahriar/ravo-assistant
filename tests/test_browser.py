"""Mocked unit tests for Phase 10 dedicated-profile Playwright browser automation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from ravo.core.config import BrowserConfig
from ravo.security.permissions import PermissionManager
from ravo.tools.browser import BrowserSession, register_browser_tools
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import ToolRegistry


def test_browser_session_uses_dedicated_profile_and_verifies_navigation(tmp_path: Path) -> None:
    profile = tmp_path / "dedicated_profile"
    fake_page = MagicMock()
    fake_page.url = "https://example.com/docs"
    fake_page.title.return_value = "Example Docs"
    fake_page.inner_text.return_value = "Welcome to Example Docs. " * 200
    fake_context = MagicMock()
    fake_context.pages = [fake_page]

    cfg = BrowserConfig(profile_dir=str(profile), max_page_chars=500)
    session = BrowserSession(cfg, context=fake_context, resolve_dns=False)
    registry = ToolRegistry()
    register_browser_tools(registry, session)
    executor = ToolExecutor(registry, permissions=PermissionManager(confirm_fn=None))

    assert session.profile_path == profile.resolve()

    # Valid public URL navigates and returns verified title/url/bounded untrusted content
    res = executor.execute("browser_navigate", {"url": "https://example.com/docs"})
    assert res.ok is True
    assert res.data["url"] == "https://example.com/docs"
    assert res.data["title"] == "Example Docs"
    assert res.data["untrusted_external_content"] is True
    assert len(res.data["content"]) <= 500

    # Private/local URL is blocked
    bad = executor.execute("browser_navigate", {"url": "http://127.0.0.1:11434"})
    assert bad.ok is False
    assert "Blocked" in (bad.error or "")

    # Read current page works without confirmation
    read_res = executor.execute("browser_read_page", {})
    assert read_res.ok is True
    assert read_res.data["title"] == "Example Docs"

    # Sensitive click & fill are blocked without user confirmation
    click_denied = executor.execute("browser_click", {"selector": "button#submit"})
    assert click_denied.ok is False
    assert "confirmation" in (click_denied.error or "").lower()

    fill_denied = executor.execute(
        "browser_fill", {"selector": "input[name=q]", "value": "hello"}
    )
    assert fill_denied.ok is False
    assert "confirmation" in (fill_denied.error or "").lower()


def test_browser_sensitive_actions_succeed_when_confirmed(tmp_path: Path) -> None:
    fake_locator = MagicMock()
    fake_page = MagicMock()
    fake_page.url = "https://example.com/form"
    fake_page.title.return_value = "Form"
    fake_page.locator.return_value.first = fake_locator
    fake_context = MagicMock()
    fake_context.pages = [fake_page]

    session = BrowserSession(
        BrowserConfig(profile_dir=str(tmp_path / "p")),
        context=fake_context,
        resolve_dns=False,
    )
    registry = ToolRegistry()
    register_browser_tools(registry, session)
    executor = ToolExecutor(registry, permissions=PermissionManager(confirm_fn=lambda _t, _a: True))

    fill_ok = executor.execute("browser_fill", {"selector": "#search", "value": "ravo"})
    assert fill_ok.ok is True
    fake_locator.fill.assert_called_once()

    click_ok = executor.execute("browser_click", {"selector": "#go"})
    assert click_ok.ok is True
    fake_locator.click.assert_called_once()


def test_browser_session_runs_all_calls_on_single_affinity_thread(tmp_path: Path) -> None:
    import threading

    thread_ids: list[int] = []
    fake_page = MagicMock()
    fake_page.url = "https://example.com"

    def _title():
        thread_ids.append(threading.get_ident())
        return "Example"

    fake_page.title.side_effect = _title
    fake_page.inner_text.return_value = "hello"
    fake_context = MagicMock()
    fake_context.pages = [fake_page]
    fake_context.close.side_effect = lambda: thread_ids.append(threading.get_ident())

    session = BrowserSession(
        BrowserConfig(profile_dir=str(tmp_path / "p")),
        context=fake_context,
        resolve_dns=False,
    )
    session.navigate("https://example.com")
    session.read_current_page()
    session.close()

    assert len(thread_ids) == 3
    assert len(set(thread_ids)) == 1
