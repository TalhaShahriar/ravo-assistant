"""Local redacted audit logging for Ravo tool executions."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ravo.core.paths import get_audit_log_path

_SENSITIVE_KEY_PARTS = ("password", "secret", "token", "key", "auth", "cookie", "credential")


def redact_args(args: dict[str, Any]) -> dict[str, Any]:
    """Redact potentially sensitive values from argument dictionaries."""
    redacted: dict[str, Any] = {}
    for k, v in args.items():
        lower = k.lower()
        if any(part in lower for part in _SENSITIVE_KEY_PARTS):
            redacted[k] = "[REDACTED]"
        elif isinstance(v, str) and len(v) > 120:
            redacted[k] = v[:117] + "..."
        else:
            redacted[k] = v
    return redacted


class AuditLogger:
    """Appends redacted JSONL audit records to a local log file."""

    def __init__(self, log_path: Path | None = None) -> None:
        self.log_path = get_audit_log_path() if log_path is None else log_path

    def record(
        self,
        *,
        tool_name: str,
        args: dict[str, Any],
        allowed: bool,
        ok: bool,
        duration_s: float,
        error: str | None = None,
    ) -> None:
        """Write a single redacted audit log entry."""
        entry = {
            "ts": datetime.now(UTC).isoformat(),
            "tool": tool_name,
            "args": redact_args(args),
            "allowed": allowed,
            "ok": ok,
            "duration_s": round(duration_s, 4),
            "error": error,
        }
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, default=str) + "\n")
