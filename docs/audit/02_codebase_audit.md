# RAVO Static Code & Architecture Audit (`02_codebase_audit.md`)

**Audit Date:** 2026-12-20  
**Role:** Independent Senior Software Architect & QA Engineer  
**Scope:** Full static inspection of all **48 Python files** in `ravo/`, entry points, configuration, orchestrator, intent router, LLM client, voice pipeline, tool registry/executor, memory, desktop control, browser automation, file intelligence, screen awareness, routines/scheduler, and PySide6 GUI.  
**Constraint Compliance:** No application source code was modified during this audit. Reflects the post-P0/P1 codebase state (including `ravo/core/paths.py`, `ReminderMonitor`, GUI confirmation bridge, `chat_with_tools` fallback, `save_routine`/`delete_routine`, `ConversationStore`/`PreferenceStore`/`ProjectStore` wiring, and `openWakeWord` error-exit fix).

---

## 1. Executive Summary

The codebase is modular, well-typed with Pydantic, has **zero circular dependencies**, **zero broken imports**, and **no `shell=True` / `eval()` / Python `exec()`**. However, static architectural analysis uncovered **2 Critical threading bugs**, **5 High-severity concurrency/lifecycle/design flaws**, and **several Medium/Low dead-code, config, and validation gaps** that are masked by single-threaded mocked unit tests.

### Finding Summary by Severity
| Severity | Count | Key Issues |
| :--- | :---: | :--- |
| **CRITICAL** | 2 | Unsynchronized shared `sqlite3.Connection` across 3+ threads; Playwright `sync_api` thread-affinity crash across per-call `ThreadPoolExecutor` workers |
| **HIGH** | 5 | Per-call `ThreadPoolExecutor` thread leaks on timeout; ONNX VAD + resampling inside PortAudio RT callback; `pyttsx3` COM STA threading hazard; `run_chat_loop` duplicate routing & split-brain history; non-streaming `AssistantOrchestrator` + unread `performance.*` config limits |
| **MEDIUM** | 6 | GUI `QThread` shutdown race & missing `deleteLater` / single-instance guard; disconnected GUI `Mute` button; false-positive deterministic regexes in `IntentRouter`; duplicate weaker URL/path validators in `applications.py`/`system.py`; `load_config()` ignores `get_app_home()` when frozen; `StateMachine.EXECUTING` unused |
| **LOW** | 5 | 22 silent `except` (`pass`/`continue`) blocks; 1-line placeholder `ravo/core/events.py`; unused symbols (`format_memories_as_context`, `calibrate_ambient`, `match_tool`); unread config flags (`wake.enabled`, `privacy.cloud_fallback`, `store_audio`, `store_screenshots`); hardcoded `"Asia/Dhaka"` defaults for open-source distribution |

---

## 2. Actual Implemented Architecture Diagram

```mermaid
flowchart TD
    subgraph Entry["CLI Entry Point (ravo/__main__.py -> ravo/cli.py)"]
        CHAT["ravo chat [--voice] [--speak]"]
        WAKE["ravo wake [--no-speak]"]
        GUI["ravo gui (PySide6 QApplication)"]
        UTIL["health / devices / listen / mic-check / speak / memory"]
    end

    subgraph Voice["Voice Pipeline (ravo/voice/)"]
        MIC["microphone.py (sounddevice InputStream)"]
        VAD["vad.py (SileroVAD ONNX inside RT callback!)"]
        OWW["wake_word.py (openWakeWord hey_jarvis ONNX)"]
        STT["stt.py (faster-whisper CPU INT8)"]
        TTS["tts.py (Kokoro-ONNX -> SAPI pyttsx3 worker thread)"]
    end

    subgraph Core["Orchestration (ravo/core/ + ravo/brain/)"]
        CHAT_HIST["Duplicate ConversationHistory in run_chat_loop"]
        ORCH["AssistantOrchestrator (non-streaming)"]
        ROUTER["IntentRouter (regex, called 2x on chat miss)"]
        SM["StateMachine (wake loop only; EXECUTING unused)"]
        OLLAMA["OllamaProvider (localhost only; chat_with_tools)"]
        EVENTS["events.py (PLACEHOLDER - unused)"]
    end

    subgraph Tools["Tools & Security (ravo/tools/ + ravo/security/)"]
        EXEC["ToolExecutor (NEW ThreadPoolExecutor per call!)"]
        PERM["PermissionManager (CLI input / GUI Qt Signal bridge)"]
        AUDIT["AuditLogger (logs/audit.jsonl)"]
        REG["ToolRegistry (29+ typed tools)"]
        PW["BrowserSession (Playwright sync_api - thread-affine!)"]
    end

    subgraph Persistence["Shared SQLite Connection (NO LOCK!)"]
        DB["MemoryDatabase (single conn, check_same_thread=False)"]
        MON["ReminderMonitor (daemon thread polling every 15s)"]
        STORES["Memory / Conversation / Preference / Project / Routine"]
    end

    subgraph UI["PySide6 GUI (ravo/ui/)"]
        WIN["QMainWindow + QThread _Worker + _UiBridge"]
        MUTE["Mute button -> DUMMY local dict (disconnected!)"]
        TRAY["QSystemTrayIcon"]
    end

    CHAT --> CHAT_HIST
    CHAT --> ROUTER
    CHAT --> ORCH
    CHAT --> MIC --> STT
    CHAT --> TTS

    WAKE --> OWW
    WAKE --> MIC --> VAD
    WAKE --> SM
    WAKE --> STT
    WAKE --> ORCH
    WAKE --> TTS

    GUI --> WIN --> ORCH
    GUI --> MUTE
    GUI --> TRAY

    ORCH --> ROUTER
    ORCH --> OLLAMA
    ORCH --> EXEC
    ROUTER --> EXEC

    EXEC --> PERM
    EXEC --> AUDIT
    EXEC --> REG
    REG --> PW
    REG --> STORES
    STORES --> DB
    MON --> DB
    ORCH --> STORES
    EXEC --> DB
```

---

## 3. Actual Execution Flow (Startup → Shutdown)

### A. `ravo chat [--voice] [--speak]`
1. `load_config(args.config)` loads `config.yaml`/`config.local.yaml` from **CWD** (not `get_app_home()`).
2. Instantiates `OllamaProvider`, `MemoryDatabase` (SQLite + migrations v1/v2), `MemoryManager`, `BrowserSession`, `ToolRegistry`.
3. Registers all 9 tool groups: `system`, `applications`, `windows_control`, `memory`, `web`, `browser`, `files`, `vision`, `scheduler`, `routines`.
4. Creates `ToolExecutor` with `_cli_confirm_tool` (`input()`), `AuditLogger`, and `history_recorder=db.record_tool_history`.
5. Starts `ReminderMonitor` daemon thread (immediately checks due/missed reminders, then polls every 15s).
6. Enters `run_chat_loop()`:
   - Optional push-to-talk capture (`record_push_to_talk` on background thread → `FasterWhisperSTT.transcribe`).
   - Checks slash commands (`/exit`, `/clear`, `/tools`, `/primary`, `/fallback`, `/model`, `/models`, `/stats`).
   - Runs `router.try_handle(text)` **first** (note: bypasses `orchestrator._persist()`, so deterministic turns are NOT saved to SQLite `messages`!).
   - If unmatched, calls `orchestrator.handle_turn(text)`, which runs `router.try_handle(text)` **again**, then calls `OllamaProvider.chat_with_tools()` (non-streaming, up to 3 tool calls with dedup).
   - If `--speak`, calls `SpeechSynthesizer.speak(reply, wait=True)` synchronously after text finishes.
7. `finally`: calls `monitor.stop()`, `tts.close()`, `browser_session.close()`, `db.close()`.

### B. `ravo wake [--no-speak]`
1. Same setup as `chat` (registers all tool groups, starts `ReminderMonitor`).
2. `run_wake_loop()` opens `sd.InputStream` (80ms / 1280-sample blocks) feeding `WakeWordDetector.process_frame()` (`hey_jarvis_v0.1.onnx`).
3. On trigger: transitions `StateMachine` (`LISTENING`), captures speech with `record_vad_utterance()` (Silero VAD ONNX inside PortAudio callback), transitions `TRANSCRIBING` → `THINKING` → calls `orchestrator.handle_turn()` (never enters `EXECUTING`) → `SPEAKING` (with `wake_det.set_speaking(True)` half-duplex suppression) → `FOLLOW_UP`.
4. On `WakeWordError`: prints error and returns exit code `1`. On `AudioCaptureError`/`STTError`: backs off `0.5s`, exits `1` after 3 consecutive errors.
5. `finally`: `monitor.stop()`, `tts.close()`, `browser_session.close()`, `db.close()`.

### C. `ravo gui`
1. Same setup as `chat` (all tool groups registered; `PermissionManager(confirm_fn=None)`).
2. `launch_desktop_ui()` creates `QApplication`, `QMainWindow`, `_UiBridge`, `QSystemTrayIcon`.
3. `on_ready` attaches thread-safe Qt `Signal`+`Event` confirmation callback via `permissions.set_confirm_fn()` and starts `ReminderMonitor` emitting `notification_received` signal.
4. Each message spawns a new `QThread` running `_Worker.run()` → `orchestrator.handle_turn(msg)`.
5. `Mute` button toggles local dummy dict `muted_state["muted"]` (not wired to mic/wake/TTS).
6. On exit (`app.exec()` returns), `on_close()` runs `monitor.stop()`, `browser_session.close()`, `db.close()` **without waiting for an in-flight `_Worker` `QThread`**.

---

## 4. Static Check Results Across All Categories

| Audit Check | Result | Notes |
| :--- | :---: | :--- |
| Broken imports / circular dependencies | **PASS** | AST import graph across 48 files is strictly acyclic (DAG). |
| Unsafe execution (`shell=True`, `eval`, `exec`, `pickle.load`) | **PASS** | None found in `ravo/` (only Qt `app.exec()`). |
| Function signatures & protocol compatibility | **PASS (minor caveat)** | `OllamaProvider`, `FasterWhisperSTT`, `KokoroTTSProvider` satisfy Protocols. `_capture_push_to_talk_once` uses a `try/except TypeError` shim for `level_callback`. |
| Incorrect async execution | **N/A (sync threaded)** | Codebase uses threads, not `asyncio`. Threading issues found below (C-01, C-02, H-01, H-02, H-03). |
| Unbounded conversation history | **PASS** | `ConversationHistory` bounds both `max_turns` (10) and `max_chars` (12,000). |
| Features bypassing orchestrator/permissions | **PARTIAL** | All registered tools run through `ToolExecutor` + `PermissionManager`. `run_chat_loop` calls `router.try_handle()` before `orchestrator.handle_turn()` (still goes through `ToolExecutor`, just bypasses `ConversationStore`). |

---

## 5. Detailed Findings (Prioritized)

### CRITICAL

#### C-01: Unsynchronized Shared `sqlite3.Connection` Across Multiple Threads
- **Files:** [database.py](file:///i:/WEB%20APP/Real/Ravo/ravo/memory/database.py#L113-L125), [scheduler.py](file:///i:/WEB%20APP/Real/Ravo/ravo/automation/scheduler.py#L179-L216), [executor.py](file:///i:/WEB%20APP/Real/Ravo/ravo/tools/executor.py#L85-L109), [cli.py](file:///i:/WEB%20APP/Real/Ravo/ravo/cli.py#L940-L1070)
- **Root Cause:** `MemoryDatabase` opens a single `sqlite3.Connection` with `check_same_thread=False` and no shared `threading.RLock`. Simultaneously, `ReminderMonitor` queries/commits from a daemon thread, `AssistantOrchestrator` persists messages from the main/GUI-worker thread, and `ToolExecutor` executes DB tools (`remember_memory`, `add_reminder`, `save_routine`, etc.) on ephemeral worker threads. `ReminderMonitor._lock` only serializes `ReminderMonitor` against itself.
- **Impact:** Under concurrent reminder polling + tool execution or chat persistence, SQLite can raise `ProgrammingError`, `OperationalError: database is locked`, or interleave uncommitted writes.
- **Proposed Fix:** Add a `self.lock = RLock()` on `MemoryDatabase` and route DB operations through a context-managed locked helper (or use thread-local SQLite connections in WAL mode with `timeout=5.0`).

#### C-02: Playwright `sync_api` Thread-Affinity Crash Across Per-Call Worker Threads
- **Files:** [browser.py](file:///i:/WEB%20APP/Real/Ravo/ravo/tools/browser.py#L46-L144), [executor.py](file:///i:/WEB%20APP/Real/Ravo/ravo/tools/executor.py#L85-L109)
- **Root Cause:** `ToolExecutor.execute()` creates a brand-new `ThreadPoolExecutor(max_workers=1)` for **every** tool invocation. `BrowserSession._ensure_page()` initializes Playwright's `sync_api` (which is strictly greenlet/thread-affine) inside whichever thread runs the first `browser_navigate` call. Subsequent `browser_read_page`, `browser_click`, `browser_fill`, and `session.close()` calls run on different threads.
- **Impact:** After the first browser navigation, any subsequent browser tool call or shutdown `close()` can fail with `greenlet.error: Cannot switch to a different thread` / Playwright thread error.
- **Proposed Fix:** Run all `BrowserSession` calls on a single dedicated browser worker thread (or queue) owned by `BrowserSession`, and close Playwright on that same thread.

---

### HIGH

#### H-01: Per-Call `ThreadPoolExecutor` Leaks Threads on Timeout
- **File:** [executor.py](file:///i:/WEB%20APP/Real/Ravo/ravo/tools/executor.py#L85-L109)
- **Root Cause:** Creating a new `ThreadPoolExecutor(max_workers=1)` on every tool call adds overhead and calls `shutdown(wait=False, cancel_futures=True)` on timeout, which cannot interrupt an already-running blocking C/network call.
- **Impact:** Repeated slow/hanging tool calls accumulate orphaned background threads and sockets.
- **Proposed Fix:** Use a bounded reusable `ThreadPoolExecutor` (or dedicated per-tool timeout guard) and expose `close()` on `ToolExecutor`.

#### H-02: Heavy Resampling & ONNX VAD Run Inside PortAudio Real-Time Callback
- **File:** [microphone.py](file:///i:/WEB%20APP/Real/Ravo/ravo/voice/microphone.py#L149-L157)
- **Root Cause:** `record_vad_utterance()` invokes `resample_audio()` and `vad.is_speech()` (ONNX inference) directly inside the `sounddevice.InputStream` callback thread.
- **Impact:** Under CPU load (e.g., alongside Ollama), callback execution can exceed the 32ms buffer budget, causing audio dropouts, overflows, and missed speech endings.
- **Proposed Fix:** Push raw `mono` frames into a bounded `queue.Queue` inside the callback and run resampling + Silero VAD on the consumer loop thread.

#### H-03: Windows COM / `pyttsx3` Threading Hazards in `SapiTTSProvider`
- **File:** [tts.py](file:///i:/WEB%20APP/Real/Ravo/ravo/voice/tts.py#L173-L202)
- **Root Cause:** `SapiTTSProvider.speak()` runs `pyttsx3.init()` inside `SpeechSynthesizer`'s worker thread without `comtypes.CoInitialize()`/`CoUninitialize()`, while `stop()` invokes `engine.stop()` from another thread without synchronization.
- **Impact:** Can trigger COM apartment warnings, silent failures, or hang/crash on Windows when interrupting SAPI speech.
- **Proposed Fix:** Initialize/uninitialize COM per worker thread (`comtypes.CoInitialize()` / `CoUninitialize()`) and synchronize engine state transitions safely.

#### H-04: Duplicate Routing & Split-Brain Conversation History in `run_chat_loop`
- **File:** [cli.py](file:///i:/WEB%20APP/Real/Ravo/ravo/cli.py#L316-L445)
- **Root Cause:** `run_chat_loop()` maintains both a local `history: ConversationHistory` and `orchestrator.history`, calls `router.try_handle()` before calling `orchestrator.handle_turn()` (which calls `router.try_handle()` a second time on misses), and skips `ConversationStore` persistence on deterministic matches.
- **Impact:** Double regex work on every LLM turn, diverged histories between `history` and `orchestrator.history`, and deterministic chat turns missing from persisted SQLite conversations.
- **Proposed Fix:** Delegate all turns (when `executor` is present) directly to `orchestrator.handle_turn()` and remove the duplicate `history` and pre-call `router.try_handle()` branch.

#### H-05: Non-Streaming Orchestrator & Unenforced `performance.*` Limits
- **Files:** [assistant.py](file:///i:/WEB%20APP/Real/Ravo/ravo/core/assistant.py#L112-L120), [config.py](file:///i:/WEB%20APP/Real/Ravo/ravo/core/config.py#L54-L60)
- **Root Cause:** `AssistantOrchestrator` always calls non-streaming `chat_with_tools()`. Meanwhile `config.performance.max_concurrent_heavy_inference`, `max_loaded_llm_models`, and `vision_on_demand` are **never read anywhere** in `ravo/` (only 1 occurrence each: their field definitions).
- **Impact:** Users see zero streaming output in `chat` and `gui`, and concurrent heavy inference (LLM + STT + vision) is not gated by a shared semaphore/lock.
- **Proposed Fix:** Add a shared inference semaphore in `core` driven by `performance.max_concurrent_heavy_inference` and support optional streaming callback when tools are not returned.

---

### MEDIUM

#### M-01: GUI `QThread` Lifecycle & Shutdown Race
- **File:** [window.py](file:///i:/WEB%20APP/Real/Ravo/ravo/ui/window.py#L139-L195)
- **Root Cause:** `QThread` / `_Worker` objects are stored in `active_refs` and overwritten per turn without `deleteLater()` cleanup. No `closeEvent` waits for an active worker thread before `on_close()` closes `db` and `browser_session`. No single-instance lock exists.
- **Impact:** Closing the window during a turn can close SQLite/Playwright out from under the running worker thread; repeated sends retain stale signal wiring.
- **Proposed Fix:** Connect `thread.finished` to `deleteLater()`, add a `closeEvent` that cancels/waits briefly for any active worker before `on_close()`, and add a local single-instance lock (e.g. `QLockFile`).

#### M-02: Disconnected `Mute` Button in `ravo gui`
- **File:** [cli.py](file:///i:/WEB%20APP/Real/Ravo/ravo/cli.py#L1055-L1060)
- **Root Cause:** `_toggle_mute()` only flips a local dict `muted_state["muted"]` not attached to any mic/wake/TTS instance.
- **Impact:** Clicking `Mute` updates the UI label to `MIC: MUTED` without muting anything.
- **Proposed Fix:** Attach mute state to a shared audio/wake controller or label the GUI clearly as text-only until voice is wired into `gui`.

#### M-03: Over-Broad Deterministic Regexes in `IntentRouter`
- **File:** [router.py](file:///i:/WEB%20APP/Real/Ravo/ravo/core/router.py#L15-L46)
- **Root Cause:** `_MUTE_RE`, `_VOLUME_RE`, `_TIME_RE`, `_DATE_RE`, and `_OPEN_APP_RE` match substrings inside general questions (e.g. `"how do I mute a tab in Chrome?"` triggers `mute_audio(muted=True)` immediately!).
- **Impact:** Unintended desktop side effects from ordinary conversational questions.
- **Proposed Fix:** Anchor command patterns (`^...$`) or exclude interrogative prefixes (`how`, `why`, `can you explain`).

#### M-04: Duplicate Weaker Validators in `applications.py` & `system.py`
- **Files:** [applications.py](file:///i:/WEB%20APP/Real/Ravo/ravo/tools/applications.py#L112-L128), [system.py](file:///i:/WEB%20APP/Real/Ravo/ravo/tools/system.py#L173-L185)
- **Root Cause:** `_validate_public_url()` does NOT resolve DNS (unlike `web.py:validate_public_http_url()`), so DNS hostnames resolving to loopback/private IPs bypass it in `open_website`. `_is_within_approved_roots()` duplicates a weaker check than `files.py:resolve_approved_path()`.
- **Impact:** Inconsistent SSRF and sensitive-file protections across tools.
- **Proposed Fix:** Reuse `validate_public_http_url()` and `resolve_approved_path()` directly.

#### M-05: `load_config()` Ignores `get_app_home()` When Frozen
- **File:** [config.py](file:///i:/WEB%20APP/Real/Ravo/ravo/core/config.py#L161-L169)
- **Root Cause:** Checks `Path("config.yaml")` and `Path("config.local.yaml")` relative to CWD instead of `get_app_home()`.
- **Impact:** Packaged `Ravo.exe` launched from Windows login startup won't find user config stored under `%LOCALAPPDATA%\Ravo\config.yaml`.
- **Proposed Fix:** Search `get_app_home()` as well as CWD (or prefer `get_app_home()` when `is_frozen()`).

#### M-06: `AssistantState.EXECUTING` Never Transitioned
- **Files:** [state.py](file:///i:/WEB%20APP/Real/Ravo/ravo/core/state.py), [cli.py](file:///i:/WEB%20APP/Real/Ravo/ravo/cli.py#L720-L825)
- **Root Cause:** `AssistantOrchestrator` does not accept a `StateMachine` or state callback.
- **Impact:** Voice status indicator stays on `THINKING` during tool execution instead of showing `EXECUTING`.
- **Proposed Fix:** Accept an optional `on_state` callback in `AssistantOrchestrator.handle_turn()`.

---

### LOW

#### L-01: 22 Silent `except` (`pass`/`continue`) Blocks
- **Files:** AST scan across `ravo/` found 47 broad `except Exception` handlers, 22 of which silently `pass`/`continue` (notably `scheduler.py:218,223`, `assistant.py:72,180`, `browser.py:135,142`, `executor.py:134`, `analyzer.py:117`, `tts.py:161,201,298`, `window.py:184`).
- **Proposed Fix:** Emit `logging.getLogger(__name__).debug(...)` or `.warning(...)` where failures matter operationally.

#### L-02: Placeholder Module `ravo/core/events.py`
- **File:** [events.py](file:///i:/WEB%20APP/Real/Ravo/ravo/core/events.py#L1) — 1-line placeholder, zero imports.
- **Proposed Fix:** Remove or implement when unifying CLI/GUI event streams.

#### L-03: Unused Helper Symbols
- `format_memories_as_context` ([summaries.py](file:///i:/WEB%20APP/Real/Ravo/ravo/memory/summaries.py#L58)) — 1 occurrence in `ravo/`.
- `calibrate_ambient` ([wake_word.py](file:///i:/WEB%20APP/Real/Ravo/ravo/voice/wake_word.py#L109)) — 1 occurrence in `ravo/`.
- `match_tool` ([router.py](file:///i:/WEB%20APP/Real/Ravo/ravo/core/router.py#L139)) — 1 occurrence in `ravo/`.

#### L-04: Unread Configuration Flags
- `wake.enabled` — `0` runtime checks in `ravo/`.
- `privacy.cloud_fallback`, `privacy.store_audio`, `privacy.store_screenshots` — `1` occurrence each (field definitions only; enforced by omission rather than explicit checks).

#### L-05: Hardcoded `"Asia/Dhaka"` Default Timezone
- **Files:** [config.py](file:///i:/WEB%20APP/Real/Ravo/ravo/core/config.py#L18), [system.py](file:///i:/WEB%20APP/Real/Ravo/ravo/tools/system.py#L34), [scheduler.py](file:///i:/WEB%20APP/Real/Ravo/ravo/automation/scheduler.py#L58)
- **Impact:** Reasonable for the owner's machine, but open-source users outside Bangladesh will get Dhaka time until they create a `config.yaml`.
- **Proposed Fix:** Consider defaulting to `"local"` (using system timezone) in `config.example.yaml` / code for public open-source releases, with `"Asia/Dhaka"` as an optional override.
