"""Persistent SQLite reminder scheduler with missed-job and duplicate handling."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from threading import Event, Lock, Thread
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from ravo.memory.database import MemoryDatabase
from ravo.tools.registry import (
    EmptyToolArgs,
    RiskLevel,
    StrictToolArgs,
    ToolDefinition,
    ToolRegistry,
)


class ReminderEntry(BaseModel):
    """A persisted reminder record."""

    id: int
    message: str
    due_at_utc: str
    timezone: str
    status: str
    missed: bool = False
    created_at: str
    triggered_at: str | None = None


def _row_to_reminder(row: Any) -> ReminderEntry:
    return ReminderEntry(
        id=int(row["id"]),
        message=str(row["message"]),
        due_at_utc=str(row["due_at_utc"]),
        timezone=str(row["timezone"]),
        status=str(row["status"]),
        missed=bool(row["missed"]),
        created_at=str(row["created_at"]),
        triggered_at=str(row["triggered_at"]) if row["triggered_at"] is not None else None,
    )


def parse_due_to_utc(due_at_iso: str, timezone: str = "local") -> datetime:
    """Parse an ISO datetime string into timezone-aware UTC."""
    parsed = datetime.fromisoformat(due_at_iso.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        if not timezone or timezone.strip().lower() == "local":
            tz = datetime.now().astimezone().tzinfo or UTC
        else:
            try:
                tz = ZoneInfo(timezone)
            except Exception:
                tz = UTC
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(UTC)


class ReminderScheduler:
    """Stores and checks persistent reminders in SQLite without arbitrary payloads."""

    def __init__(self, db: MemoryDatabase, *, default_timezone: str = "local") -> None:
        self.db = db
        self.default_timezone = default_timezone

    def add_reminder(
        self,
        message: str,
        due_at_iso: str,
        *,
        timezone: str | None = None,
    ) -> ReminderEntry:
        """Persist a new reminder, preventing duplicates with same message and due time."""
        cleaned = message.strip()
        if not cleaned:
            raise ValueError("Reminder message cannot be empty.")
        tz_name = timezone or self.default_timezone
        due_utc = parse_due_to_utc(due_at_iso, tz_name).isoformat()

        with self.db.lock:
            existing = self.db.conn.execute(
                """
                SELECT * FROM reminders
                WHERE message = ? AND due_at_utc = ? AND status = 'pending'
                LIMIT 1
                """,
                (cleaned, due_utc),
            ).fetchone()
            if existing is not None:
                return _row_to_reminder(existing)

            cur = self.db.conn.execute(
                "INSERT INTO reminders (message, due_at_utc, timezone) VALUES (?, ?, ?)",
                (cleaned, due_utc, tz_name),
            )
            self.db.conn.commit()
            row = self.db.conn.execute(
                "SELECT * FROM reminders WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return _row_to_reminder(row)

    def list_reminders(self, *, include_completed: bool = False) -> list[ReminderEntry]:
        """Return pending reminders (or all reminders if `include_completed=True`)."""
        with self.db.lock:
            if include_completed:
                rows = self.db.conn.execute(
                    "SELECT * FROM reminders ORDER BY due_at_utc ASC, id ASC"
                ).fetchall()
            else:
                rows = self.db.conn.execute(
                    "SELECT * FROM reminders WHERE status = 'pending' "
                    "ORDER BY due_at_utc ASC, id ASC"
                ).fetchall()
            return [_row_to_reminder(r) for r in rows]

    def cancel_reminder(self, reminder_id: int) -> bool:
        """Cancel a pending reminder by ID."""
        with self.db.lock:
            cur = self.db.conn.execute(
                "UPDATE reminders SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
                (reminder_id,),
            )
            self.db.conn.commit()
            return int(cur.rowcount) > 0

    def check_due(
        self,
        *,
        now_utc: datetime | None = None,
        missed_grace_seconds: float = 60.0,
    ) -> list[ReminderEntry]:
        """Atomically trigger due/missed pending reminders and mark them triggered."""
        now = (now_utc or datetime.now(UTC)).astimezone(UTC)
        triggered: list[ReminderEntry] = []
        now_iso = now.isoformat()
        with self.db.lock:
            pending = self.db.conn.execute(
                "SELECT * FROM reminders WHERE status = 'pending' ORDER BY due_at_utc ASC, id ASC"
            ).fetchall()

            for row in pending:
                due = datetime.fromisoformat(str(row["due_at_utc"]))
                if due <= now:
                    is_missed = (now - due).total_seconds() > missed_grace_seconds
                    self.db.conn.execute(
                        """
                        UPDATE reminders
                        SET status = 'triggered', missed = ?, triggered_at = ?
                        WHERE id = ? AND status = 'pending'
                        """,
                        (1 if is_missed else 0, now_iso, row["id"]),
                    )
                    updated = self.db.conn.execute(
                        "SELECT * FROM reminders WHERE id = ?", (row["id"],)
                    ).fetchone()
                    if updated is not None:
                        triggered.append(_row_to_reminder(updated))

            if triggered:
                self.db.conn.commit()
        return triggered


class ReminderMonitor:
    """Lightweight daemon thread that periodically polls ``ReminderScheduler.check_due``."""

    def __init__(
        self,
        scheduler: ReminderScheduler,
        *,
        on_due: Callable[[list[ReminderEntry]], None],
        interval_seconds: float = 15.0,
        missed_grace_seconds: float = 60.0,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        self.scheduler = scheduler
        self._on_due = on_due
        self.interval_seconds = interval_seconds
        self.missed_grace_seconds = missed_grace_seconds
        self._stop_event = Event()
        self._lock = Lock()
        self._thread: Thread | None = None

    @property
    def is_running(self) -> bool:
        """True if the background reminder polling thread is active."""
        return self._thread is not None and self._thread.is_alive()

    def check_once(self, *, now_utc: datetime | None = None) -> list[ReminderEntry]:
        """Run one thread-safe due/missed check and invoke ``on_due`` if any fire."""
        with self._lock:
            due = self.scheduler.check_due(
                now_utc=now_utc,
                missed_grace_seconds=self.missed_grace_seconds,
            )
        if due:
            self._on_due(due)
        return due

    def start(self) -> None:
        """Start the background daemon polling thread (idempotent)."""
        if self.is_running:
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._run, name="ravo-reminder-monitor", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Stop the background polling thread cleanly."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None

    def _run(self) -> None:
        # Check immediately on startup so missed reminders surface without waiting a full interval.
        try:
            self.check_once()
        except Exception:
            pass
        while not self._stop_event.wait(timeout=self.interval_seconds):
            try:
                self.check_once()
            except Exception:
                continue


class AddReminderArgs(StrictToolArgs):
    message: str = Field(min_length=1, max_length=300)
    due_at_iso: str = Field(min_length=8, max_length=40)


class CancelReminderArgs(StrictToolArgs):
    reminder_id: int = Field(ge=1)


def register_scheduler_tools(registry: ToolRegistry, scheduler: ReminderScheduler) -> None:
    """Register persistent reminder tools."""
    for tool in (
        ToolDefinition(
            name="add_reminder",
            description="Schedule a persistent local reminder using an ISO datetime string.",
            args_schema=AddReminderArgs,
            handler=lambda args: scheduler.add_reminder(args.message, args.due_at_iso).model_dump(),
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="list_reminders",
            description="List pending persistent reminders.",
            args_schema=EmptyToolArgs,
            handler=lambda _args: {
                "reminders": [r.model_dump() for r in scheduler.list_reminders()]
            },
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="cancel_reminder",
            description="Cancel a pending reminder by its numeric ID.",
            args_schema=CancelReminderArgs,
            handler=lambda args: {
                "reminder_id": args.reminder_id,
                "cancelled": scheduler.cancel_reminder(args.reminder_id),
            },
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="check_due_reminders",
            description="Check and trigger any due or missed reminders.",
            args_schema=EmptyToolArgs,
            handler=lambda _args: {
                "triggered": [r.model_dump() for r in scheduler.check_due()]
            },
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
    ):
        registry.register(tool)
