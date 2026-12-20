"""Safe, non-destructive end-to-end integration verification script for Ravo."""

from __future__ import annotations

import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw

from ravo.automation.routines import RoutineManager, register_routine_tools
from ravo.brain.ollama_client import LLMUnavailableError, ModelNotFoundError, OllamaProvider
from ravo.core.assistant import AssistantOrchestrator
from ravo.core.config import LLMConfig, RavoConfig
from ravo.memory.database import MemoryDatabase
from ravo.memory.retrieval import MemoryManager, register_memory_tools
from ravo.memory.summaries import ConversationStore
from ravo.security.audit import AuditLogger
from ravo.security.permissions import PermissionManager
from ravo.tools.executor import ToolExecutor
from ravo.tools.files import register_file_tools
from ravo.tools.registry import ToolRegistry
from ravo.tools.system import register_system_tools
from ravo.tools.web import WebResearchError, validate_public_http_url
from ravo.vision.ocr import extract_ocr_text


def main() -> int:
    results: list[tuple[str, bool, str]] = []

    def record(name: str, ok: bool, detail: str) -> None:
        results.append((name, ok, detail))
        label = "PASS" if ok else "FAIL"
        print(f"[{label}] {name}: {detail}")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        db_path = tmp / "ravo.db"
        audit_path = tmp / "audit.jsonl"
        approved = tmp / "docs"
        approved.mkdir()
        sample_doc = approved / "note.txt"
        sample_doc.write_text("RAVO integration doc", encoding="utf-8")

        cfg = RavoConfig()
        provider = OllamaProvider(cfg.llm)
        db = MemoryDatabase(db_path)
        mem = MemoryManager(db)
        reg = ToolRegistry()
        register_system_tools(reg)
        register_memory_tools(reg, mem)
        register_file_tools(reg, approved_roots=[str(approved)])
        perms = PermissionManager(confirm_fn=None)
        audit = AuditLogger(audit_path)
        exec_ = ToolExecutor(
            reg,
            permissions=perms,
            audit=audit,
            history_recorder=db.record_tool_history,
        )
        rm = RoutineManager(db)
        register_routine_tools(reg, rm, exec_)
        store = ConversationStore(db)
        orch = AssistantOrchestrator(cfg, provider, exec_, conversation_store=store)

        # W1: Text -> Orchestrator -> IntentRouter -> Response
        r1 = orch.handle_turn("What time is it?")
        record("W1_text_router", r1.routed_deterministically and bool(r1.text), r1.text)

        # W2: Live Ollama turn
        r2 = orch.handle_turn("Reply with only the word OK.")
        model_used = r2.metrics.model if r2.metrics else None
        dur_s = r2.metrics.total_duration_s if r2.metrics else None
        record(
            "W2_live_ollama_turn",
            bool(r2.text.strip()) and not r2.cancelled,
            f"reply={r2.text!r} model={model_used} dur={dur_s}s",
        )

        # W3: Conversation + Memory persistence across restart
        orch.handle_turn("remember that my test token is alpha42")
        cid = orch._conversation_id
        exec_.close()
        db.close()

        db2 = MemoryDatabase(db_path)
        mem2 = MemoryManager(db2)
        recalled = mem2.recall("alpha42")
        msgs = ConversationStore(db2).get_messages(cid) if cid is not None else []
        record(
            "W3_restart_persistence",
            len(recalled) >= 1 and len(msgs) >= 4,
            f"recalled={len(recalled)} msgs={len(msgs)}",
        )

        # W4: Routine save (permission-gated) -> execute -> audit + tool_history
        reg2 = ToolRegistry()
        register_system_tools(reg2)
        register_memory_tools(reg2, mem2)
        perms2 = PermissionManager(confirm_fn=lambda _t, _a: True)
        exec2 = ToolExecutor(
            reg2,
            permissions=perms2,
            audit=audit,
            history_recorder=db2.record_tool_history,
        )
        rm2 = RoutineManager(db2)
        register_routine_tools(reg2, rm2, exec2)
        sr = exec2.execute(
            "save_routine", {"name": "check", "steps": [{"tool_name": "get_current_time"}]}
        )
        rr = exec2.execute("run_routine", {"name": "check"})
        th_count = int(db2.conn.execute("SELECT COUNT(*) FROM tool_history").fetchone()[0])
        audit_lines = len(audit_path.read_text(encoding="utf-8").strip().splitlines())
        record(
            "W4_routine_audit_history",
            sr.ok and rr.ok and th_count >= 2 and audit_lines >= 2,
            f"tool_history={th_count} audit_lines={audit_lines}",
        )

        # W5: Real Tesseract OCR on synthetic in-memory image
        img = Image.new("RGB", (320, 80), "white")
        draw = ImageDraw.Draw(img)
        draw.text((20, 30), "RAVO OCR OK", fill="black")
        ocr_out = extract_ocr_text(img)
        record("W5_real_tesseract_ocr", "RAVO" in ocr_out.upper(), f"ocr={ocr_out!r}")

        # W6: File intelligence approved vs blocked
        reg_f = ToolRegistry()
        register_file_tools(reg_f, approved_roots=[str(approved)])
        exec_f = ToolExecutor(reg_f)
        f_good = exec_f.execute("read_document", {"path": str(sample_doc)})
        f_bad = exec_f.execute("read_document", {"path": r"C:\Windows\System32\drivers\etc\hosts"})
        record(
            "W6_file_approved_vs_blocked",
            f_good.ok and not f_bad.ok,
            f"good={f_good.ok} bad_err={f_bad.error}",
        )
        exec_f.close()

        # F1: Ollama unavailable
        try:
            OllamaProvider(
                LLMConfig(base_url="http://127.0.0.1:19999", timeout_seconds=2.0)
            ).list_models()
            record("F1_ollama_unavailable", False, "did not raise")
        except LLMUnavailableError as exc:
            record("F1_ollama_unavailable", True, type(exc).__name__)
        except Exception as exc:
            record("F1_ollama_unavailable", True, f"{type(exc).__name__}: {exc}")

        # F2: Missing model
        try:
            provider.chat([], model="nonexistent-ravo-model:99b")
            record("F2_missing_model", False, "did not raise")
        except ModelNotFoundError as exc:
            record("F2_missing_model", True, type(exc).__name__)
        except Exception as exc:
            record(
                "F2_missing_model",
                False,
                f"REAL BUG: raised {type(exc).__name__} instead of ModelNotFoundError: {exc}",
            )

        # F3: SSRF blocked
        try:
            validate_public_http_url("http://127.0.0.1:11434")
            record("F3_ssrf_blocked", False, "did not raise")
        except WebResearchError as exc:
            record("F3_ssrf_blocked", True, str(exc))

        # F4-F6: Permission denied, malformed args, user cancellation
        perms_deny = PermissionManager(confirm_fn=None)
        exec_deny = ToolExecutor(reg2, permissions=perms_deny)
        denied = exec_deny.execute("forget_memory", {"query": "alpha42"})
        record(
            "F4_permission_denied",
            not denied.ok and "confirmation" in (denied.error or "").lower(),
            str(denied.error),
        )
        malformed = exec_deny.execute("remember_memory", "not-a-dict")
        record("F5_malformed_tool_args", not malformed.ok, str(malformed.error))
        ev = threading.Event()
        ev.set()
        cancelled = exec_deny.execute("get_current_time", {}, cancel_event=ev)
        record(
            "F6_user_cancellation",
            cancelled.cancelled and not cancelled.ok,
            str(cancelled.error),
        )
        exec_deny.close()

        # F7: Concurrent simultaneous requests
        errs: list[str] = []

        def _worker(i: int) -> None:
            try:
                res = exec2.execute("remember_memory", {"content": f"conc-{i}"})
                if not res.ok:
                    errs.append(str(res.error))
            except Exception as exc:
                errs.append(str(exc))

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)
        record("F7_concurrent_requests", len(errs) == 0, f"errors={len(errs)} threads=6")

        exec2.close()
        db2.close()

    # W9: Real Kokoro-ONNX in-memory synthesis (no speaker playback)
    from kokoro_onnx import Kokoro

    kokoro = Kokoro("models/kokoro/kokoro-v1.0.onnx", "models/kokoro/voices-v1.0.bin")
    samples, sr = kokoro.create("Ready.", voice="bm_george", speed=1.0, lang="en-gb")
    record(
        "W9_real_kokoro_synthesis",
        len(samples) > 0 and sr > 0,
        f"samples={len(samples)} sr={sr}",
    )

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\nSUMMARY: {passed}/{len(results)} integration checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
