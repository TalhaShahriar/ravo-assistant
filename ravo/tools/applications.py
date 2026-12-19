"""Allowlisted Windows application launch, website opening, and window management tools."""

from __future__ import annotations

import ipaddress
import os
import shutil
import subprocess
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import Field

from ravo.core.config import DesktopConfig
from ravo.tools.registry import (
    EmptyToolArgs,
    RiskLevel,
    StrictToolArgs,
    ToolDefinition,
    ToolRegistry,
)

_SHELL_META_CHARS = set("&|;<>`$\n\r")

DEFAULT_APP_ALIASES: dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "vscode": "code.exe",
    "vs code": "code.exe",
    "code": "code.exe",
}

_COMMON_APP_CANDIDATES: dict[str, list[str]] = {
    "chrome.exe": [
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ],
    "code.exe": [
        r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe",
        r"%ProgramFiles%\Microsoft VS Code\Code.exe",
    ],
    "msedge.exe": [
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    ],
}


class OpenAppArgs(StrictToolArgs):
    app_name: str = Field(min_length=1, max_length=80)


class OpenWebsiteArgs(StrictToolArgs):
    target: str = Field(min_length=1, max_length=300)


class WindowQueryArgs(StrictToolArgs):
    title_query: str = Field(min_length=1, max_length=120)


class AppAliasRegistry:
    """Maps friendly application names to validated executable paths."""

    def __init__(self, custom_aliases: dict[str, str] | None = None) -> None:
        self._aliases: dict[str, str] = dict(DEFAULT_APP_ALIASES)
        for k, v in (custom_aliases or {}).items():
            self._aliases[k.strip().lower()] = v.strip()

    def resolve(self, app_name: str) -> str:
        """Resolve an allowlisted alias to an executable path, or raise ValueError."""
        key = app_name.strip().lower()
        target = self._aliases.get(key)
        if target is None:
            available = ", ".join(sorted(self._aliases))
            raise ValueError(
                f"Application {app_name!r} is not in the allowlist. Allowed: {available}"
            )

        if any(ch in _SHELL_META_CHARS for ch in target):
            raise ValueError(f"Unsafe characters in configured path for {app_name!r}")

        expanded = os.path.expandvars(target)
        path_obj = Path(expanded)
        if path_obj.is_absolute():
            if not path_obj.exists():
                raise FileNotFoundError(f"Executable not found: {path_obj}")
            return str(path_obj)

        found = shutil.which(expanded)
        if found:
            return found

        for candidate_tpl in _COMMON_APP_CANDIDATES.get(expanded.lower(), []):
            candidate = Path(os.path.expandvars(candidate_tpl))
            if candidate.exists():
                return str(candidate)

        raise FileNotFoundError(f"Application {app_name!r} ({expanded}) is not installed.")


def _validate_public_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Only http:// and https:// URLs with a valid host are allowed.")
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Local/private hosts are blocked for open_website.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local:
            raise ValueError("Private/local IP addresses are blocked for open_website.")
    except ValueError as exc:
        if "blocked" in str(exc):
            raise
    return raw_url.strip()


def _find_matching_window(title_query: str) -> Any:
    from pywinauto import Desktop

    query = title_query.strip().lower()
    windows = Desktop(backend="uia").windows()
    for win in windows:
        try:
            title = str(win.window_text() or "").strip()
        except Exception:
            continue
        if title and query in title.lower():
            return win
    raise LookupError(f"No open window matching {title_query!r} found.")


def register_application_tools(
    registry: ToolRegistry,
    desktop_config: DesktopConfig | None = None,
) -> None:
    """Register allowlisted Windows application, website, and window-control tools."""
    cfg = desktop_config or DesktopConfig()
    alias_reg = AppAliasRegistry(cfg.app_aliases)
    approved_sites = {k.strip().lower(): v for k, v in cfg.approved_websites.items()}

    def open_application(args: OpenAppArgs) -> dict[str, Any]:
        exe_path = alias_reg.resolve(args.app_name)
        proc = subprocess.Popen([exe_path], shell=False)
        return {"app_name": args.app_name, "executable": exe_path, "pid": proc.pid}

    def open_website(args: OpenWebsiteArgs) -> dict[str, Any]:
        key = args.target.strip().lower()
        url = approved_sites.get(key, args.target)
        validated = _validate_public_url(url)
        opened = webbrowser.open(validated, new=2)
        if not opened:
            raise RuntimeError(f"Failed to open browser for {validated}")
        return {"url": validated, "opened": True}

    def list_windows(_args: EmptyToolArgs) -> dict[str, Any]:
        from pywinauto import Desktop

        titles: list[str] = []
        for win in Desktop(backend="uia").windows():
            try:
                title = str(win.window_text() or "").strip()
                if title:
                    titles.append(title)
            except Exception:
                continue
        return {"count": len(titles), "windows": titles[:30]}

    def focus_window(args: WindowQueryArgs) -> dict[str, Any]:
        win = _find_matching_window(args.title_query)
        try:
            win.restore()
        except Exception:
            pass
        win.set_focus()
        return {"title": str(win.window_text()), "focused": True}

    def minimize_window(args: WindowQueryArgs) -> dict[str, Any]:
        win = _find_matching_window(args.title_query)
        win.minimize()
        return {"title": str(win.window_text()), "minimized": True}

    def maximize_window(args: WindowQueryArgs) -> dict[str, Any]:
        win = _find_matching_window(args.title_query)
        win.maximize()
        return {"title": str(win.window_text()), "maximized": True}

    def close_window(args: WindowQueryArgs) -> dict[str, Any]:
        win = _find_matching_window(args.title_query)
        title = str(win.window_text())
        win.close()
        return {"title": title, "closed": True}

    tools = [
        ToolDefinition(
            name="open_application",
            description="Launch an allowlisted Windows application by friendly alias.",
            args_schema=OpenAppArgs,
            handler=open_application,
            timeout_seconds=8.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="open_website",
            description="Open an approved website or http/https URL in the default browser.",
            args_schema=OpenWebsiteArgs,
            handler=open_website,
            timeout_seconds=5.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="list_windows",
            description="List currently open top-level Windows application titles.",
            args_schema=EmptyToolArgs,
            handler=list_windows,
            timeout_seconds=5.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="focus_window",
            description="Bring a matching open window to the foreground.",
            args_schema=WindowQueryArgs,
            handler=focus_window,
            timeout_seconds=5.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="minimize_window",
            description="Minimize a matching open window.",
            args_schema=WindowQueryArgs,
            handler=minimize_window,
            timeout_seconds=5.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="maximize_window",
            description="Maximize a matching open window.",
            args_schema=WindowQueryArgs,
            handler=maximize_window,
            timeout_seconds=5.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="close_window",
            description="Close a matching open window (requires confirmation for unsaved work).",
            args_schema=WindowQueryArgs,
            handler=close_window,
            timeout_seconds=5.0,
            risk_level=RiskLevel.HIGH,
            requires_confirmation=True,
        ),
    ]
    for tool in tools:
        registry.register(tool)
