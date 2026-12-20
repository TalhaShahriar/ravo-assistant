"""Persistent memory CRUD, FTS5 retrieval, export, and registered tools."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ravo.memory.database import MemoryDatabase
from ravo.tools.registry import RiskLevel, StrictToolArgs, ToolDefinition, ToolRegistry

_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


class MemoryEntry(BaseModel):
    """A single persisted user memory record."""

    id: int
    category: str
    content: str
    source: str
    created_at: str
    updated_at: str


def _row_to_entry(row: Any) -> MemoryEntry:
    return MemoryEntry(
        id=int(row["id"]),
        category=str(row["category"]),
        content=str(row["content"]),
        source=str(row["source"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _to_fts_query(query: str) -> str:
    tokens = _FTS_TOKEN_RE.findall(query)
    return " OR ".join(tokens)


class MemoryManager:
    """Manages remember, recall (FTS5), update, forget, and export in SQLite."""

    def __init__(self, db: MemoryDatabase) -> None:
        self.db = db

    def remember(
        self,
        content: str,
        *,
        category: str = "general",
        source: str = "user",
    ) -> MemoryEntry:
        """Store a new memory record and return it."""
        cleaned = content.strip()
        if not cleaned:
            raise ValueError("Memory content cannot be empty.")
        with self.db.lock:
            cur = self.db.conn.execute(
                "INSERT INTO memories (category, content, source) VALUES (?, ?, ?)",
                (category.strip() or "general", cleaned, source.strip() or "user"),
            )
            self.db.conn.commit()
            row = self.db.conn.execute(
                "SELECT * FROM memories WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return _row_to_entry(row)

    def recall(self, query: str, *, limit: int = 5) -> list[MemoryEntry]:
        """Search memories using FTS5 first, with a LIKE fallback."""
        cleaned = query.strip()
        if not cleaned:
            return self.list_recent(limit=limit)

        fts_q = _to_fts_query(cleaned)
        with self.db.lock:
            if fts_q:
                rows = self.db.conn.execute(
                    """
                    SELECT m.*
                    FROM memories_fts f
                    JOIN memories m ON m.id = f.rowid
                    WHERE memories_fts MATCH ?
                    ORDER BY bm25(memories_fts), m.id DESC
                    LIMIT ?
                    """,
                    (fts_q, limit),
                ).fetchall()
                if rows:
                    return [_row_to_entry(r) for r in rows]

            rows = self.db.conn.execute(
                """
                SELECT * FROM memories
                WHERE content LIKE ? OR category LIKE ?
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (f"%{cleaned}%", f"%{cleaned}%", limit),
            ).fetchall()
            return [_row_to_entry(r) for r in rows]

    def update(
        self,
        memory_id: int,
        content: str,
        *,
        category: str | None = None,
    ) -> MemoryEntry | None:
        """Update an existing memory by ID; returns updated entry or None if missing."""
        cleaned = content.strip()
        if not cleaned:
            raise ValueError("Updated memory content cannot be empty.")

        with self.db.lock:
            if category is not None:
                cur = self.db.conn.execute(
                    """
                    UPDATE memories
                    SET content = ?, category = ?, updated_at = datetime('now')
                    WHERE id = ?
                    """,
                    (cleaned, category.strip() or "general", memory_id),
                )
            else:
                cur = self.db.conn.execute(
                    """
                    UPDATE memories
                    SET content = ?, updated_at = datetime('now')
                    WHERE id = ?
                    """,
                    (cleaned, memory_id),
                )
            self.db.conn.commit()
            if cur.rowcount == 0:
                return None
            row = self.db.conn.execute(
                "SELECT * FROM memories WHERE id = ?", (memory_id,)
            ).fetchone()
            return _row_to_entry(row) if row is not None else None

    def forget(self, *, memory_id: int | None = None, query: str | None = None) -> int:
        """Delete a memory by ID or matching query; returns number of deleted rows."""
        with self.db.lock:
            if memory_id is not None:
                cur = self.db.conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
                self.db.conn.commit()
                return int(cur.rowcount)

            if query is not None and query.strip():
                matches = self.recall(query.strip(), limit=10)
                if not matches:
                    return 0
                ids = [m.id for m in matches]
                placeholders = ",".join("?" for _ in ids)
                cur = self.db.conn.execute(
                    f"DELETE FROM memories WHERE id IN ({placeholders})", ids
                )
                self.db.conn.commit()
                return int(cur.rowcount)

        return 0

    def list_recent(self, *, limit: int = 20) -> list[MemoryEntry]:
        """Return most recently updated memories."""
        with self.db.lock:
            rows = self.db.conn.execute(
                "SELECT * FROM memories ORDER BY updated_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [_row_to_entry(r) for r in rows]

    def export_json(self, dest_path: Path) -> int:
        """Export all memories to a local JSON file and return the record count."""
        with self.db.lock:
            rows = self.db.conn.execute("SELECT * FROM memories ORDER BY id ASC").fetchall()
        entries = [_row_to_entry(r).model_dump() for r in rows]
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")
        return len(entries)


class RememberArgs(StrictToolArgs):
    content: str = Field(min_length=1, max_length=1000)
    category: str = Field(default="general", min_length=1, max_length=50)


class RecallArgs(StrictToolArgs):
    query: str = Field(default="", max_length=200)
    limit: int = Field(default=5, ge=1, le=20)


class UpdateMemoryArgs(StrictToolArgs):
    memory_id: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=1000)
    category: str | None = Field(default=None, min_length=1, max_length=50)


class ForgetArgs(StrictToolArgs):
    memory_id: int | None = Field(default=None, ge=1)
    query: str | None = Field(default=None, max_length=200)


def register_memory_tools(registry: ToolRegistry, manager: MemoryManager) -> None:
    """Register remember, recall, update, and forget tools."""

    def remember_memory(args: RememberArgs) -> dict[str, Any]:
        entry = manager.remember(args.content, category=args.category, source="assistant")
        return entry.model_dump()

    def recall_memory(args: RecallArgs) -> dict[str, Any]:
        entries = manager.recall(args.query, limit=args.limit)
        return {"count": len(entries), "memories": [e.model_dump() for e in entries]}

    def update_memory(args: UpdateMemoryArgs) -> dict[str, Any]:
        updated = manager.update(args.memory_id, args.content, category=args.category)
        if updated is None:
            raise LookupError(f"Memory #{args.memory_id} not found.")
        return updated.model_dump()

    def forget_memory(args: ForgetArgs) -> dict[str, Any]:
        if args.memory_id is None and not (args.query and args.query.strip()):
            raise ValueError("Provide either memory_id or query to forget.")
        deleted = manager.forget(memory_id=args.memory_id, query=args.query)
        return {"deleted": deleted}

    for tool in (
        ToolDefinition(
            name="remember_memory",
            description="Save a persistent fact, preference, or note to local SQLite memory.",
            args_schema=RememberArgs,
            handler=remember_memory,
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="recall_memory",
            description="Search persistent local memories by keyword or topic.",
            args_schema=RecallArgs,
            handler=recall_memory,
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="update_memory",
            description="Update an existing memory entry by its numeric ID.",
            args_schema=UpdateMemoryArgs,
            handler=update_memory,
            timeout_seconds=3.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="forget_memory",
            description="Delete a persistent memory by ID or matching query.",
            args_schema=ForgetArgs,
            handler=forget_memory,
            timeout_seconds=3.0,
            risk_level=RiskLevel.MEDIUM,
            requires_confirmation=True,
        ),
    ):
        registry.register(tool)
