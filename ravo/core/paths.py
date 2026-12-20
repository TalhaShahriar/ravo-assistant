"""Runtime path resolution for source-dev and packaged Windows launches."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    """Return True when running from a PyInstaller-packaged executable."""
    return bool(getattr(sys, "frozen", False))


def get_app_home() -> Path:
    """Return the base writable directory for runtime data and logs.

    Resolution order:
    1. ``RAVO_DATA_DIR`` environment variable (if set).
    2. ``%LOCALAPPDATA%\\Ravo`` when running as a frozen executable.
    3. Current working directory (portable source-dev default).
    """
    override = os.environ.get("RAVO_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()

    if is_frozen():
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            return Path(local_app_data) / "Ravo"
        return Path.home() / "AppData" / "Local" / "Ravo"

    return Path.cwd()


def get_data_dir() -> Path:
    """Return the writable data directory (under ``%LOCALAPPDATA%\\Ravo`` when frozen)."""
    base = get_app_home()
    return base / "data"


def get_logs_dir() -> Path:
    """Return the writable logs directory (under ``%LOCALAPPDATA%\\Ravo`` when frozen)."""
    base = get_app_home()
    return base / "logs"


def get_db_path() -> Path:
    """Return the default SQLite database path."""
    return get_data_dir() / "ravo.db"


def get_audit_log_path() -> Path:
    """Return the default redacted audit log JSONL path."""
    return get_logs_dir() / "audit.jsonl"


def resolve_runtime_path(configured: str) -> Path:
    """Resolve a configured relative runtime path against ``get_app_home()`` when frozen."""
    candidate = Path(configured).expanduser()
    if candidate.is_absolute():
        return candidate
    if is_frozen() or os.environ.get("RAVO_DATA_DIR", "").strip():
        return get_app_home() / candidate
    return candidate
