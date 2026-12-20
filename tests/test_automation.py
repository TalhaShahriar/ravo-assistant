"""Unit tests for Phase 13 persistent reminders and declarative routines."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from ravo.automation.routines import RoutineManager, RoutineStep, register_routine_tools
from ravo.automation.scheduler import ReminderScheduler, register_scheduler_tools
from ravo.memory.database import SCHEMA_VERSION, MemoryDatabase
from ravo.security.permissions import PermissionManager
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import EmptyToolArgs, RiskLevel, ToolDefinition, ToolRegistry


def test_reminders_persist_dedup_and_handle_missed_jobs(tmp_path: Path) -> None:
    db_path = tmp_path / "sched.db"
    base = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)

    # Session 1: schedule reminders + test duplicate prevention
    db1 = MemoryDatabase(db_path)
    assert db1.schema_version() == SCHEMA_VERSION
    sched1 = ReminderScheduler(db1, default_timezone="Asia/Dhaka")
    r1 = sched1.add_reminder("Drink water", (base + timedelta(minutes=5)).isoformat())
    r1_dup = sched1.add_reminder("Drink water", (base + timedelta(minutes=5)).isoformat())
    assert r1.id == r1_dup.id
    r2 = sched1.add_reminder("Stand up", (base + timedelta(minutes=20)).isoformat())
    assert sched1.cancel_reminder(r2.id) is True
    db1.close()

    # Session 2 (restart): missed reminder triggers with missed=True, only once
    db2 = MemoryDatabase(db_path)
    sched2 = ReminderScheduler(db2, default_timezone="Asia/Dhaka")
    due = sched2.check_due(now_utc=base + timedelta(minutes=30))
    assert len(due) == 1
    assert due[0].message == "Drink water"
    assert due[0].missed is True
    # Running check_due again does not duplicate trigger
    assert sched2.check_due(now_utc=base + timedelta(minutes=35)) == []
    db2.close()


def test_routines_enforce_permissions_on_sensitive_steps(tmp_path: Path) -> None:
    db = MemoryDatabase(tmp_path / "routines.db")
    reg = ToolRegistry()
    reg.register(
        ToolDefinition(
            name="safe_step",
            description="Safe step",
            args_schema=EmptyToolArgs,
            handler=lambda _a: {"ok": True},
            risk_level=RiskLevel.LOW,
        )
    )
    reg.register(
        ToolDefinition(
            name="danger_step",
            description="Sensitive step",
            args_schema=EmptyToolArgs,
            handler=lambda _a: {"done": True},
            risk_level=RiskLevel.HIGH,
            requires_confirmation=True,
        )
    )
    executor = ToolExecutor(reg, permissions=PermissionManager(confirm_fn=None))
    mgr = RoutineManager(db)
    mgr.save_routine(
        "morning",
        "Morning check",
        [
            RoutineStep(tool_name="safe_step"),
            RoutineStep(tool_name="danger_step"),
        ],
    )
    register_scheduler_tools(reg, ReminderScheduler(db))
    register_routine_tools(reg, mgr, executor)

    res = executor.execute("run_routine", {"name": "morning"})
    assert res.ok is True
    step_results = res.data["results"]
    assert step_results[0]["ok"] is True
    assert step_results[1]["ok"] is False
    assert "confirmation" in (step_results[1]["error"] or "").lower()
    db.close()
