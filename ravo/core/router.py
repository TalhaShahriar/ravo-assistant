"""Deterministic intent router for common simple commands (bypasses LLM)."""

from __future__ import annotations

import re
from threading import Event
from typing import Any

from pydantic import BaseModel

from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import ToolResult

_TIME_RE = re.compile(
    r"\b(what(?:'s| is)?(?: the)?(?: current)? time|current time|time now|tell me the time)\b"
)
_DATE_RE = re.compile(
    r"\b(what(?:'s| is)?(?: the| today'?s)? date|current date|today'?s date|what day is it)\b"
)
_CPU_RE = re.compile(r"\b(cpu usage|cpu load|processor usage|how much cpu)\b")
_MEM_RE = re.compile(r"\b(memory usage|ram usage|free ram|available memory|how much ram)\b")
_SYS_RE = re.compile(
    r"\b(system info|system specs|os version|my specs|hardware info|"
    r"what processor|which processor|processor do i have|what cpu|which cpu|cpu do i have)\b"
)
_BATTERY_RE = re.compile(r"\b(battery status|battery level|battery percentage|how much battery)\b")
_DISK_RE = re.compile(r"\b(disk usage|disk space|storage space|free space)\b")
_LIST_WIN_RE = re.compile(r"\b(list windows|open windows|show windows)\b")
_OPEN_APP_RE = re.compile(r"^(?:open|launch|start)\s+([a-z0-9 ._+-]{2,50})$")
_VOLUME_RE = re.compile(r"\b(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*(?:%|percent)?\b")
_MUTE_RE = re.compile(r"\b(mute|unmute)(?:\s+(?:audio|sound|volume))?\b")
_MEDIA_PAUSE_RE = re.compile(r"\b(pause|stop)\s+(?:music|media|playback|song|video)\b")
_MEDIA_PLAY_RE = re.compile(r"\b(play|resume)\s+(?:music|media|playback|song)\b")
_MEDIA_NEXT_RE = re.compile(r"\b(?:next|skip)\s+(?:track|song|music)\b")
_MEDIA_PREV_RE = re.compile(r"\b(?:previous|prev|back)\s+(?:track|song|music)\b")
_POWER_RE = re.compile(
    r"\b(lock screen|lock computer|sleep computer|shutdown computer|restart computer)\b"
)
_REMEMBER_RE = re.compile(r"^remember(?:\s+that)?\s+(.+)$", re.IGNORECASE)
_RECALL_RE = re.compile(
    r"^(?:what do you remember(?: about)?|recall(?: memory)?(?: about)?)\s*(.*)$"
)
_FORGET_RE = re.compile(r"^forget(?:\s+about)?\s+(.+)$")
_WEB_SEARCH_RE = re.compile(
    r"^(?:search(?: the)? web(?: for)?|web search(?: for)?|look up)\s+(.+)$"
)
_BATTERY_RE = re.compile(r"\b(battery status|battery level|battery percentage|how much battery)\b")
_DISK_RE = re.compile(r"\b(disk usage|disk space|storage space|free space)\b")
_LIST_WIN_RE = re.compile(r"\b(list windows|open windows|show windows)\b")
_OPEN_APP_RE = re.compile(r"^(?:open|launch|start)\s+([a-z0-9 ._+-]{2,50})$")
_VOLUME_RE = re.compile(r"\b(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*(?:%|percent)?\b")
_MUTE_RE = re.compile(r"\b(mute|unmute)(?:\s+(?:audio|sound|volume))?\b")
_MEDIA_PAUSE_RE = re.compile(r"\b(pause|stop)\s+(?:music|media|playback|song|video)\b")
_MEDIA_PLAY_RE = re.compile(r"\b(play|resume)\s+(?:music|media|playback|song)\b")
_MEDIA_NEXT_RE = re.compile(r"\b(?:next|skip)\s+(?:track|song|music)\b")
_MEDIA_PREV_RE = re.compile(r"\b(?:previous|prev|back)\s+(?:track|song|music)\b")
_POWER_RE = re.compile(
    r"\b(lock screen|lock computer|sleep computer|shutdown computer|restart computer)\b"
)
_REMEMBER_RE = re.compile(r"^remember(?:\s+that)?\s+(.+)$", re.IGNORECASE)
_RECALL_RE = re.compile(
    r"^(?:what do you remember(?: about)?|recall(?: memory)?(?: about)?)\s*(.*)$"
)
_FORGET_RE = re.compile(r"^forget(?:\s+about)?\s+(.+)$")
_WEB_SEARCH_RE = re.compile(
    r"^(?:search(?: the)? web(?: for)?|web search(?: for)?|look up)\s+(.+)$"
)


class RouteMatch(BaseModel):
    """Result of deterministic intent routing."""

    matched: bool
    tool_name: str | None = None
    response: str = ""
    tool_result: ToolResult | None = None


class IntentRouter:
    """Routes simple deterministic commands directly to verified tools."""

    def __init__(self, executor: ToolExecutor) -> None:
        self.executor = executor

    def match(self, user_text: str) -> tuple[str, dict[str, Any]] | None:
        """Return `(tool_name, args)` for deterministic commands, or None for LLM."""
        lower = user_text.strip().lower()
        if not lower or len(lower) > 120:
            return None

        if _TIME_RE.search(lower):
            return ("get_current_time", {})
        if _DATE_RE.search(lower):
            return ("get_current_date", {})
        if _CPU_RE.search(lower):
            return ("get_cpu_usage", {})
        if _MEM_RE.search(lower):
            return ("get_memory_usage", {})
        if _SYS_RE.search(lower):
            return ("get_system_info", {})
        if _BATTERY_RE.search(lower):
            return ("get_battery_status", {})
        if _DISK_RE.search(lower):
            return ("get_disk_usage", {})
        if _LIST_WIN_RE.search(lower):
            return ("list_windows", {})

        rem_match = _REMEMBER_RE.match(user_text.strip())
        if rem_match and lower.startswith("remember"):
            content = rem_match.group(1).strip()
            if content:
                return ("remember_memory", {"content": content})

        rec_match = _RECALL_RE.match(lower)
        if rec_match:
            query = rec_match.group(1).strip().rstrip("?.!")
            return ("recall_memory", {"query": query})

        fgt_match = _FORGET_RE.match(lower)
        if fgt_match:
            query = fgt_match.group(1).strip().rstrip("?.!")
            if query:
                return ("forget_memory", {"query": query})

        web_match = _WEB_SEARCH_RE.match(lower)
        if web_match:
            query = web_match.group(1).strip().rstrip("?.!")
            if query:
                return ("web_search", {"query": query, "max_results": 3})

        vol_match = _VOLUME_RE.search(lower)
        if vol_match:
            level = max(0, min(100, int(vol_match.group(1))))
            return ("set_volume", {"level": level})

        mute_match = _MUTE_RE.search(lower)
        if mute_match:
            return ("mute_audio", {"muted": mute_match.group(1) == "mute"})

        if _MEDIA_PAUSE_RE.search(lower):
            return ("media_control", {"action": "pause"})
        if _MEDIA_PLAY_RE.search(lower):
            return ("media_control", {"action": "play"})
        if _MEDIA_NEXT_RE.search(lower):
            return ("media_control", {"action": "next"})
        if _MEDIA_PREV_RE.search(lower):
            return ("media_control", {"action": "previous"})

        power_match = _POWER_RE.search(lower)
        if power_match:
            phrase = power_match.group(1)
            action = phrase.split()[0]
            return ("system_power", {"action": action})

        open_match = _OPEN_APP_RE.match(lower)
        if open_match:
            app_name = open_match.group(1).strip()
            return ("open_application", {"app_name": app_name})

        return None

    def match_tool(self, user_text: str) -> str | None:
        """Return only the matched deterministic tool name, or None."""
        found = self.match(user_text)
        return found[0] if found is not None else None

    def try_handle(
        self,
        user_text: str,
        *,
        cancel_event: Event | None = None,
    ) -> RouteMatch:
        """Execute a deterministically matched tool and format a truthful response."""
        found = self.match(user_text)
        if found is None:
            return RouteMatch(matched=False)

        tool_name, args = found
        result = self.executor.execute(tool_name, args, cancel_event=cancel_event)
        if not result.ok:
            return RouteMatch(
                matched=True,
                tool_name=tool_name,
                response=f"Unable to run {tool_name}: {result.error}",
                tool_result=result,
            )

        return RouteMatch(
            matched=True,
            tool_name=tool_name,
            response=_format_tool_response(tool_name, result.data),
            tool_result=result,
        )


def _format_tool_response(tool_name: str, data: dict[str, Any]) -> str:
    if tool_name == "get_current_time":
        return f"The current time is {data['time']} ({data['timezone']})."
    if tool_name == "get_current_date":
        return f"Today is {data['readable']} ({data['date']})."
    if tool_name == "get_cpu_usage":
        freq = f" at {int(data['freq_mhz'])} MHz" if data.get("freq_mhz") else ""
        return (
            f"Current CPU usage is {data['cpu_percent']}% across "
            f"{data['cores_logical']} logical cores{freq}."
        )
    if tool_name == "get_memory_usage":
        return (
            f"Memory usage is {data['percent_used']}% "
            f"({data['used_gb']} GB used, {data['available_gb']} GB available "
            f"of {data['total_gb']} GB total)."
        )
    if tool_name == "get_system_info":
        proc = data.get("processor") or data["machine"]
        return (
            f"Running {data['os']} {data['os_release']} ({data['machine']}), "
            f"processor {proc} "
            f"({data['cpu_cores_physical']} physical / "
            f"{data['cpu_cores_logical']} logical cores), "
            f"Python {data['python_version']}, {data['total_ram_gb']} GB RAM."
        )
    if tool_name == "get_battery_status":
        if not data.get("present"):
            return str(data.get("message", "No battery detected."))
        state = "plugged in" if data.get("power_plugged") else "on battery"
        return f"Battery is at {data['percent']}% ({state})."
    if tool_name == "get_disk_usage":
        return (
            f"Disk {data['path']} is {data['percent_used']}% used "
            f"({data['free_gb']} GB free of {data['total_gb']} GB)."
        )
    if tool_name == "open_application":
        return f"Opened {data['app_name']} ({data['executable']})."
    if tool_name == "set_volume":
        return f"Volume set to {data['volume_percent']}%."
    if tool_name == "mute_audio":
        return "Audio muted." if data.get("muted") else "Audio unmuted."
    if tool_name == "media_control":
        return f"Media command '{data['action']}' sent."
    if tool_name == "list_windows":
        titles = ", ".join(data.get("windows", [])[:10])
        return f"Found {data['count']} open windows: {titles}."
    if tool_name == "system_power":
        return f"Power action '{data['action']}' executed."
    if tool_name == "remember_memory":
        return f"Saved to memory #{data['id']}: {data['content']}"
    if tool_name == "recall_memory":
        items = data.get("memories", [])
        if not items:
            return "No matching memories found."
        lines = [f"#{m['id']}: {m['content']}" for m in items]
        return "Recalled memories: " + " | ".join(lines)
    if tool_name == "forget_memory":
        return f"Removed {data.get('deleted', 0)} matching memory record(s)."
    if tool_name == "web_search":
        items = data.get("results", [])
        if not items:
            return f"No web results found for '{data.get('query', '')}'."
        lines = [f"- {r['title']}: {r['url']}" for r in items]
        return "Web search sources (untrusted external content):\n" + "\n".join(lines)
    return str(data)
