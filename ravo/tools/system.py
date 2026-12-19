"""Initial read-only system tools for Ravo."""

from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import psutil
from pydantic import Field

from ravo.tools.registry import (
    EmptyToolArgs,
    RiskLevel,
    StrictToolArgs,
    ToolDefinition,
    ToolRegistry,
)


def _now_in_timezone(timezone: str) -> datetime:
    try:
        return datetime.now(ZoneInfo(timezone))
    except Exception:
        return datetime.now().astimezone()


def register_system_tools(registry: ToolRegistry, *, timezone: str = "Asia/Dhaka") -> None:
    """Register the five initial read-only system inspection tools."""

    def get_current_time(_args: EmptyToolArgs) -> dict[str, Any]:
        now = _now_in_timezone(timezone)
        return {
            "time": now.strftime("%I:%M %p").lstrip("0"),
            "time_24h": now.strftime("%H:%M:%S"),
            "timezone": str(now.tzinfo or timezone),
        }

    def get_current_date(_args: EmptyToolArgs) -> dict[str, Any]:
        now = _now_in_timezone(timezone)
        return {
            "date": now.strftime("%Y-%m-%d"),
            "weekday": now.strftime("%A"),
            "readable": now.strftime("%A, %B %d, %Y"),
            "timezone": str(now.tzinfo or timezone),
        }

    def get_system_info(_args: EmptyToolArgs) -> dict[str, Any]:
        mem = psutil.virtual_memory()
        py_ver = (
            f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        )
        return {
            "os": platform.system(),
            "os_release": platform.release(),
            "os_version": platform.version(),
            "machine": platform.machine(),
            "processor": platform.processor() or platform.machine(),
            "python_version": py_ver,
            "cpu_cores_logical": psutil.cpu_count(logical=True) or 0,
            "cpu_cores_physical": psutil.cpu_count(logical=False) or 0,
            "total_ram_gb": round(mem.total / (1024**3), 2),
        }

    def get_cpu_usage(_args: EmptyToolArgs) -> dict[str, Any]:
        percent = float(psutil.cpu_percent(interval=0.2))
        freq = psutil.cpu_freq()
        return {
            "cpu_percent": round(percent, 1),
            "cores_logical": psutil.cpu_count(logical=True) or 0,
            "freq_mhz": round(freq.current, 0) if freq else None,
        }

    def get_memory_usage(_args: EmptyToolArgs) -> dict[str, Any]:
        mem = psutil.virtual_memory()
        return {
            "percent_used": round(float(mem.percent), 1),
            "used_gb": round(mem.used / (1024**3), 2),
            "available_gb": round(mem.available / (1024**3), 2),
            "total_gb": round(mem.total / (1024**3), 2),
        }

    tools = [
        ToolDefinition(
            name="get_current_time",
            description="Get the current local time.",
            args_schema=EmptyToolArgs,
            handler=get_current_time,
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="get_current_date",
            description="Get the current local date and day of the week.",
            args_schema=EmptyToolArgs,
            handler=get_current_date,
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="get_system_info",
            description="Get OS, Python, CPU core count, and total RAM summary.",
            args_schema=EmptyToolArgs,
            handler=get_system_info,
            timeout_seconds=5.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="get_cpu_usage",
            description="Measure current CPU utilization percentage.",
            args_schema=EmptyToolArgs,
            handler=get_cpu_usage,
            timeout_seconds=5.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
        ToolDefinition(
            name="get_memory_usage",
            description="Measure current RAM usage, available memory, and total memory.",
            args_schema=EmptyToolArgs,
            handler=get_memory_usage,
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
            requires_confirmation=False,
        ),
    ]
    for tool in tools:
        registry.register(tool)


class DiskArgs(StrictToolArgs):
    path: str = Field(default="C:\\", min_length=1, max_length=20)


class VolumeArgs(StrictToolArgs):
    level: int = Field(ge=0, le=100)


class MuteArgs(StrictToolArgs):
    muted: bool


class MediaArgs(StrictToolArgs):
    action: Literal["play", "pause", "play_pause", "next", "previous"]


class FolderArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=300)


class ClipboardWriteArgs(StrictToolArgs):
    text: str = Field(min_length=1, max_length=4000)


class ControlledTypeArgs(StrictToolArgs):
    expected_window_title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=500)
    press_enter: bool = False


class PowerArgs(StrictToolArgs):
    action: Literal["lock", "sleep", "shutdown", "restart"]


def _is_within_approved_roots(target: Path, roots: list[str]) -> bool:
    if not roots:
        return False
    resolved = target.resolve()
    for root in roots:
        try:
            root_resolved = Path(root).expanduser().resolve()
            if resolved == root_resolved or resolved.is_relative_to(root_resolved):
                return True
        except Exception:
            continue
    return False


def register_windows_control_tools(
    registry: ToolRegistry,
    *,
    approved_roots: list[str] | None = None,
) -> None:
    """Register Phase 06 Windows audio, media, storage, clipboard, typing, and power tools."""
    roots = list(approved_roots or [])

    def get_battery_status(_args: EmptyToolArgs) -> dict[str, Any]:
        battery = psutil.sensors_battery()
        if battery is None:
            return {"present": False, "message": "No battery detected (desktop power)."}
        return {
            "present": True,
            "percent": round(float(battery.percent), 1),
            "power_plugged": bool(battery.power_plugged),
            "secsleft": int(battery.secsleft) if battery.secsleft >= 0 else None,
        }

    def get_disk_usage(args: DiskArgs) -> dict[str, Any]:
        usage = psutil.disk_usage(args.path)
        return {
            "path": args.path,
            "percent_used": round(float(usage.percent), 1),
            "used_gb": round(usage.used / (1024**3), 2),
            "free_gb": round(usage.free / (1024**3), 2),
            "total_gb": round(usage.total / (1024**3), 2),
        }

    def set_volume(args: VolumeArgs) -> dict[str, Any]:
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        try:
            speakers = AudioUtilities.GetSpeakers()
            speakers.EndpointVolume.SetMasterVolumeLevelScalar(args.level / 100.0, None)
            return {"volume_percent": args.level}
        finally:
            comtypes.CoUninitialize()

    def mute_audio(args: MuteArgs) -> dict[str, Any]:
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        try:
            speakers = AudioUtilities.GetSpeakers()
            speakers.EndpointVolume.SetMute(int(args.muted), None)
            return {"muted": args.muted}
        finally:
            comtypes.CoUninitialize()

    def media_control(args: MediaArgs) -> dict[str, Any]:
        import pyautogui

        key_map = {
            "play": "playpause",
            "pause": "playpause",
            "play_pause": "playpause",
            "next": "nexttrack",
            "previous": "prevtrack",
        }
        pyautogui.press(key_map[args.action])
        return {"action": args.action, "sent": True}

    def open_approved_folder(args: FolderArgs) -> dict[str, Any]:
        candidate = Path(args.path).expanduser()
        resolved = candidate.resolve()
        if not _is_within_approved_roots(resolved, roots):
            raise PermissionError(
                f"Folder {str(resolved)!r} is outside privacy.approved_roots."
            )
        if not resolved.exists() or not resolved.is_dir():
            raise FileNotFoundError(f"Approved folder not found: {resolved}")
        os.startfile(str(resolved))
        return {"path": str(resolved), "opened": True}

    def read_clipboard(_args: EmptyToolArgs) -> dict[str, Any]:
        import pyperclip

        content = str(pyperclip.paste() or "")
        return {"length": len(content), "text": content[:1000]}

    def write_clipboard(args: ClipboardWriteArgs) -> dict[str, Any]:
        import pyperclip

        pyperclip.copy(args.text)
        return {"written": True, "length": len(args.text)}

    def type_text_in_window(args: ControlledTypeArgs) -> dict[str, Any]:
        import pyautogui
        import pygetwindow as gw

        active = gw.getActiveWindow()
        active_title = str(getattr(active, "title", "") or "")
        if args.expected_window_title.lower() not in active_title.lower():
            raise RuntimeError(
                f"Active window {active_title!r} does not match expected "
                f"{args.expected_window_title!r}."
            )
        pyautogui.write(args.text, interval=0.01)
        if args.press_enter:
            pyautogui.press("enter")
        return {"window": active_title, "typed_chars": len(args.text)}

    def system_power(args: PowerArgs) -> dict[str, Any]:
        if args.action == "lock":
            ok = bool(ctypes.windll.user32.LockWorkStation())
            return {"action": "lock", "ok": ok}
        if args.action == "sleep":
            subprocess.run(
                ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
                shell=False,
                check=True,
            )
            return {"action": "sleep", "ok": True}
        if args.action == "shutdown":
            subprocess.run(["shutdown", "/s", "/t", "5"], shell=False, check=True)
            return {"action": "shutdown", "scheduled_seconds": 5}
        subprocess.run(["shutdown", "/r", "/t", "5"], shell=False, check=True)
        return {"action": "restart", "scheduled_seconds": 5}

    tools = [
        ToolDefinition(
            name="get_battery_status",
            description="Check battery percentage and charging status if present.",
            args_schema=EmptyToolArgs,
            handler=get_battery_status,
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="get_disk_usage",
            description="Check disk space usage for a drive path (default C:\\).",
            args_schema=DiskArgs,
            handler=get_disk_usage,
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="set_volume",
            description="Set Windows master speaker volume (0 to 100).",
            args_schema=VolumeArgs,
            handler=set_volume,
            timeout_seconds=4.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="mute_audio",
            description="Mute or unmute Windows master speaker audio.",
            args_schema=MuteArgs,
            handler=mute_audio,
            timeout_seconds=4.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="media_control",
            description="Control media playback (play, pause, next, previous).",
            args_schema=MediaArgs,
            handler=media_control,
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="open_approved_folder",
            description="Open a folder inside configured privacy.approved_roots.",
            args_schema=FolderArgs,
            handler=open_approved_folder,
            timeout_seconds=5.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="read_clipboard",
            description="Read current clipboard text (requires user confirmation).",
            args_schema=EmptyToolArgs,
            handler=read_clipboard,
            timeout_seconds=3.0,
            risk_level=RiskLevel.MEDIUM,
            requires_confirmation=True,
        ),
        ToolDefinition(
            name="write_clipboard",
            description="Write text to the Windows clipboard (requires user confirmation).",
            args_schema=ClipboardWriteArgs,
            handler=write_clipboard,
            timeout_seconds=3.0,
            risk_level=RiskLevel.MEDIUM,
            requires_confirmation=True,
        ),
        ToolDefinition(
            name="type_text_in_window",
            description="Type text into a verified active window (requires confirmation).",
            args_schema=ControlledTypeArgs,
            handler=type_text_in_window,
            timeout_seconds=8.0,
            risk_level=RiskLevel.HIGH,
            requires_confirmation=True,
        ),
        ToolDefinition(
            name="system_power",
            description="Lock, sleep, restart, or shut down Windows (requires confirmation).",
            args_schema=PowerArgs,
            handler=system_power,
            timeout_seconds=8.0,
            risk_level=RiskLevel.HIGH,
            requires_confirmation=True,
        ),
    ]
    for tool in tools:
        registry.register(tool)
