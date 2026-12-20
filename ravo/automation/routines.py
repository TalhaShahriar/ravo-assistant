"""Declarative local routines persisted in SQLite and executed through ToolExecutor."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from ravo.memory.database import MemoryDatabase
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import (
    EmptyToolArgs,
    RiskLevel,
    StrictToolArgs,
    ToolDefinition,
    ToolRegistry,
    ToolResult,
)


class RoutineStep(BaseModel):
    """A single declarative tool step inside a routine (no arbitrary shell payloads)."""

    tool_name: str = Field(min_length=1, max_length=80)
    args: dict[str, Any] = Field(default_factory=dict)


class RoutineDefinition(BaseModel):
    """A persisted declarative routine."""

    name: str
    description: str = ""
    steps: list[RoutineStep]


class RoutineManager:
    """Stores and runs declarative routines through `ToolExecutor` permission gates."""

    def __init__(self, db: MemoryDatabase) -> None:
        self.db = db

    def save_routine(
        self,
        name: str,
        description: str,
        steps: list[RoutineStep],
    ) -> RoutineDefinition:
        """Create or update a declarative routine in SQLite."""
        key = name.strip().lower()
        if not key:
            raise ValueError("Routine name cannot be empty.")
        steps_json = json.dumps([s.model_dump() for s in steps])
        with self.db.lock:
            self.db.conn.execute(
                """
                INSERT INTO routines (name, description, steps_json)
                VALUES (?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    description = excluded.description,
                    steps_json = excluded.steps_json,
                    updated_at = datetime('now')
                """,
                (key, description.strip(), steps_json),
            )
            self.db.conn.commit()
        return RoutineDefinition(name=key, description=description.strip(), steps=steps)

    def list_routines(self) -> list[RoutineDefinition]:
        """List all saved declarative routines."""
        with self.db.lock:
            rows = self.db.conn.execute("SELECT * FROM routines ORDER BY name ASC").fetchall()
        out: list[RoutineDefinition] = []
        for row in rows:
            raw_steps = json.loads(str(row["steps_json"]))
            out.append(
                RoutineDefinition(
                    name=str(row["name"]),
                    description=str(row["description"]),
                    steps=[RoutineStep.model_validate(s) for s in raw_steps],
                )
            )
        return out

    def get_routine(self, name: str) -> RoutineDefinition | None:
        """Fetch a single routine by name."""
        key = name.strip().lower()
        with self.db.lock:
            row = self.db.conn.execute("SELECT * FROM routines WHERE name = ?", (key,)).fetchone()
        if row is None:
            return None
        raw_steps = json.loads(str(row["steps_json"]))
        return RoutineDefinition(
            name=str(row["name"]),
            description=str(row["description"]),
            steps=[RoutineStep.model_validate(s) for s in raw_steps],
        )

    def delete_routine(self, name: str) -> bool:
        """Delete a saved routine by name."""
        key = name.strip().lower()
        with self.db.lock:
            cur = self.db.conn.execute("DELETE FROM routines WHERE name = ?", (key,))
            self.db.conn.commit()
            return int(cur.rowcount) > 0

    def run_routine(self, name: str, executor: ToolExecutor) -> list[ToolResult]:
        """Execute each routine step through `ToolExecutor` so permissions are enforced."""
        routine = self.get_routine(name)
        if routine is None:
            raise LookupError(f"Routine {name!r} not found.")
        results: list[ToolResult] = []
        for step in routine.steps:
            results.append(executor.execute(step.tool_name, step.args))
        return results


class RunRoutineArgs(StrictToolArgs):
    name: str = Field(min_length=1, max_length=80)


class SaveRoutineArgs(StrictToolArgs):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    steps: list[RoutineStep] = Field(min_length=1, max_length=10)


def register_routine_tools(
    registry: ToolRegistry,
    manager: RoutineManager,
    executor: ToolExecutor,
) -> None:
    """Register `list_routines`, `save_routine`, `delete_routine`, and `run_routine` tools."""
    for tool in (
        ToolDefinition(
            name="list_routines",
            description="List saved declarative automation routines.",
            args_schema=EmptyToolArgs,
            handler=lambda _args: {
                "routines": [r.model_dump() for r in manager.list_routines()]
            },
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="save_routine",
            description="Create or update a declarative routine (requires user confirmation).",
            args_schema=SaveRoutineArgs,
            handler=lambda args: manager.save_routine(
                args.name, args.description, args.steps
            ).model_dump(),
            timeout_seconds=3.0,
            risk_level=RiskLevel.MEDIUM,
            requires_confirmation=True,
        ),
        ToolDefinition(
            name="delete_routine",
            description="Delete a saved declarative routine by name (requires confirmation).",
            args_schema=RunRoutineArgs,
            handler=lambda args: {
                "name": args.name,
                "deleted": manager.delete_routine(args.name),
            },
            timeout_seconds=3.0,
            risk_level=RiskLevel.MEDIUM,
            requires_confirmation=True,
        ),
        ToolDefinition(
            name="run_routine",
            description="Run a saved declarative routine (sensitive steps still require approval).",
            args_schema=RunRoutineArgs,
            handler=lambda args: {
                "routine": args.name,
                "results": [r.model_dump() for r in manager.run_routine(args.name, executor)],
            },
            timeout_seconds=30.0,
            risk_level=RiskLevel.LOW,
        ),
    ):
        registry.register(tool)
