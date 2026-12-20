"""Opt-in Windows user-level login startup manager for Ravo (no admin required)."""

from __future__ import annotations

import argparse
import sys
import winreg
from pathlib import Path

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "Ravo"


def _default_command() -> str:
    root = Path(__file__).resolve().parent.parent
    exe = root / "dist" / "Ravo" / "Ravo.exe"
    if exe.exists():
        return f'"{exe}" gui'
    return f'"{sys.executable}" -m ravo gui'


def enable_startup(command: str | None = None) -> str:
    """Register Ravo for current-user Windows login startup."""
    cmd = command or _default_command()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, cmd)
    return cmd


def disable_startup() -> bool:
    """Remove Ravo from current-user Windows login startup."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, _VALUE_NAME)
        return True
    except FileNotFoundError:
        return False


def get_startup_status() -> str | None:
    """Return the configured startup command, or None if disabled."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, _VALUE_NAME)
            return str(value)
    except FileNotFoundError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage opt-in Windows login startup for Ravo.")
    parser.add_argument("action", choices=("enable", "disable", "status"))
    args = parser.parse_args()

    if args.action == "enable":
        cmd = enable_startup()
        print(f"Enabled login startup for current user: {cmd}")
        return 0
    if args.action == "disable":
        removed = disable_startup()
        print("Disabled login startup." if removed else "Login startup was not enabled.")
        return 0

    current = get_startup_status()
    print(f"Enabled: {current}" if current else "Disabled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
