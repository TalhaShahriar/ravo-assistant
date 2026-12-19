"""Unit tests for Phase 08 SQLite + FTS5 persistent memory."""

from __future__ import annotations

import json
from pathlib import Path

from ravo.core.router import IntentRouter
from ravo.memory.database import SCHEMA_VERSION, MemoryDatabase
from ravo.memory.retrieval import MemoryManager, register_memory_tools
from ravo.memory.summaries import ConversationStore, format_memories_as_context
from ravo.security.permissions import PermissionManager
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import ToolRegistry


def test_memory_persists_across_restart_with_fts5_crud_and_export(tmp_path: Path) -> None:
    db_path = tmp_path / "ravo_test.db"

    # Session 1: remember and update
    db1 = MemoryDatabase(db_path)
    assert db1.schema_version() == SCHEMA_VERSION
    mgr1 = MemoryManager(db1)
    saved = mgr1.remember("My favorite editor is VS Code", category="preferences")
    assert saved.id >= 1
    updated = mgr1.update(saved.id, "My favorite editor is VS Code with Vim mode")
    assert updated is not None
    assert "Vim mode" in updated.content
    db1.close()

    # Session 2 (simulates restart): recall via FTS5, export, and forget
    db2 = MemoryDatabase(db_path)
    mgr2 = MemoryManager(db2)
    recalled = mgr2.recall("Vim mode")
    assert len(recalled) == 1
    assert recalled[0].id == saved.id

    ctx = format_memories_as_context(recalled)
    assert "untrusted reference data" in ctx
    assert "Vim mode" in ctx

    export_path = tmp_path / "export.json"
    count = mgr2.export_json(export_path)
    assert count == 1
    exported = json.loads(export_path.read_text(encoding="utf-8"))
    assert exported[0]["content"] == "My favorite editor is VS Code with Vim mode"

    deleted = mgr2.forget(memory_id=saved.id)
    assert deleted == 1
    assert mgr2.recall("Vim mode") == []
    db2.close()


def test_conversation_store_persists_messages(tmp_path: Path) -> None:
    db = MemoryDatabase(tmp_path / "conv.db")
    store = ConversationStore(db)
    cid = store.start_conversation("Test session")
    store.append_message(cid, "user", "Hello Ravo")
    store.append_message(cid, "assistant", "Hello Talha.")
    msgs = store.get_messages(cid)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["content"] == "Hello Talha."
    db.close()


def test_memory_tools_and_router_with_permission_gate(tmp_path: Path) -> None:
    db = MemoryDatabase(tmp_path / "tools_mem.db")
    mgr = MemoryManager(db)
    reg = ToolRegistry()
    register_memory_tools(reg, mgr)

    # Without confirmation, remember/recall work, but forget is blocked
    exec_no_confirm = ToolExecutor(reg, permissions=PermissionManager(confirm_fn=None))
    router = IntentRouter(exec_no_confirm)

    r_rem = router.try_handle("Remember that I drink black coffee")
    assert r_rem.matched is True
    assert r_rem.tool_result is not None and r_rem.tool_result.ok is True

    r_rec = router.try_handle("What do you remember about coffee?")
    assert r_rec.matched is True
    assert "black coffee" in r_rec.response

    r_fgt_denied = router.try_handle("Forget black coffee")
    assert r_fgt_denied.matched is True
    assert r_fgt_denied.tool_result is not None and r_fgt_denied.tool_result.ok is False

    # With confirmation, forget succeeds
    exec_confirm = ToolExecutor(reg, permissions=PermissionManager(confirm_fn=lambda _t, _a: True))
    router_confirm = IntentRouter(exec_confirm)
    r_fgt_ok = router_confirm.try_handle("Forget black coffee")
    assert r_fgt_ok.matched is True
    assert r_fgt_ok.tool_result is not None and r_fgt_ok.tool_result.ok is True
    assert mgr.recall("coffee") == []
    db.close()
