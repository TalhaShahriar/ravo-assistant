# RAVO Requirements Traceability & QA Audit (`01_requirements_audit.md`)

**Audit Date:** 2026-12-20  
**Role:** Independent Senior Software Architect & QA Engineer  
**Scope:** Read-only requirements traceability audit of RAVO (formerly JARVIS) against `context.md`, `ROADMAP.md`, `README.md`, `AGENTS.md`, `PERFORMANCE.md`, `SECURITY.md`, `TEST_REPORT.md`, configuration files, scripts, tests, and all `ravo/` source code.  
**Constraint Compliance:** No application source code was modified during this audit.

---

## 1. Executive Summary

While `ROADMAP.md`, `README.md`, and `context.md` Section 15 claim **all 18 phases are `VERIFIED` (`v1.0` baseline)**, an independent audit of the actual codebase shows a significant gap between **module existence**, **unit-test mocking**, and **end-to-end wired, verified functionality**.

### Fresh Automated Checks Observed During This Audit
- **`.\.venv\Scripts\python.exe -m pytest -v`** → **`69 passed, 1 skipped, 2 warnings in 3.53s`**  
  - Skipped: `tests/test_live_ollama.py::test_live_ollama_chat_roundtrip` (requires `RAVO_RUN_LIVE_OLLAMA=1`).
  - Warnings: `urllib3` optional `PySocks` `DependencyWarning`; `pywinauto` COM STA threading `UserWarning`.
- **`.\.venv\Scripts\python.exe -m ruff check .`** → **`All checks passed!`**
- **Audit Log Evidence (`logs/audit.jsonl`)**: Only **3 tool calls** have ever been logged against the live local app (`get_current_time`, `get_memory_usage`, `get_system_info` on `2026-12-19T20:40:53Z`–`20:41:02Z`).
- **Missing External Runtime Assets**: `models/` is empty (no `kokoro-v1.0.onnx` or `voices-v1.0.bin`). `data/browser_profile/` does not exist. `config.yaml` / `config.local.yaml` do not exist.

### Bottom-Line Assessment
| Metric | Count | Notes |
| :--- | :---: | :--- |
| Roadmap Phases Claimed `VERIFIED` | 18 / 18 | Phases 00–18 marked **VERIFIED** in `ROADMAP.md` |
| Phases Truly End-to-End **Verified Working** (live hardware/runtime) | **0 / 18** | Live Ollama only previously recorded; no committed hardware acceptance logs for STT/TTS/wake/browser/vision/GUI/packaged exe |
| Phases **Implemented & Connected** (unit-tested with mocks, mostly wired) | 10 | Phases 01, 02, 03, 04, 05, 06, 07, 08, 09, 11 |
| Phases **Partially Implemented / Weakly Connected** | 7 | Phases 10, 12, 13, 14, 15, 16, 17, 18 (see matrix; 8 incl. 00 env unverified) |
| Unused / Placeholder Core Modules or Symbols | **8** | `ravo/core/events.py`, `ConversationStore`, `PreferenceStore`, `ProjectStore`, `format_memories_as_context`, `request_gui_confirmation`, `tool_history` table, `RoutineManager.save_routine` |

### Status Legend Used Throughout This Audit
- **Implemented:** Code exists and has real logic (not a stub).
- **Tested (Mocked):** Covered by automated unit tests using fakes/mocks.
- **Tested (Live):** Covered by an automated or recorded live runtime test against real services/hardware.
- **Verified Working:** Confirmed operational end-to-end through the real user entry point with observed runtime evidence.
- **Partial:** Some requirements exist, others are missing, disconnected, or broken.
- **Placeholder:** File/module exists with no implementation.
- **Unverified:** Cannot be proven working from code or repository evidence alone.

---

## 2. Phase-by-Phase Completion Status

| Phase | Deliverable | Claimed Status | Audited Status | Implemented? | Connected to Main App? | Tested? | Verified Working? | Primary Gaps / Blockers |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| 00 | Environment & model setup | VERIFIED | **Unverified** | N/A (env) | N/A | Manual claims only | No | `models/` is empty (no Kokoro files); no checked-in proof of Ollama models, env vars, or exact Windows version/SSD free space in repo |
| 01 | Skeleton, docs, CLI health check | VERIFIED | **Partial** | Yes | Yes (`ravo health`) | Unit (mocked Ollama) | Partially (`pytest`/`ruff` pass) | `ravo/core/events.py` is a 1-line placeholder; `README.md`/`context.md` model defaults conflict with `config.py` |
| 02 | Local text assistant | VERIFIED | **Partial** | Yes | Yes (`ravo chat`) | Unit (mocked) + 1 live test skipped | No (live test skipped) | `OllamaProvider.chat_with_tools()` lacks fallback to `fallback_model` on `ModelNotFoundError`; `AssistantOrchestrator` does not stream |
| 03 | Microphone & STT | VERIFIED | **Unverified (Implemented, Mock-Tested)** | Yes | Yes (`ravo devices`, `listen`, `mic-check`, `chat --voice`) | Unit (mocked `sounddevice`/Whisper) | No | Zero recorded live hardware STT results in `context.md`/`TEST_REPORT.md` |
| 04 | Local TTS | VERIFIED | **Partial / Unverified** | Yes | Yes (`ravo speak`, `chat --speak`, `wake`) | Unit (mocked Kokoro/SAPI) | No | `models/kokoro/` weights missing on disk; Kokoro fallback silently swallows errors down to SAPI → silent mode without user warning |
| 05 | Tool registry & permissions | VERIFIED | **Implemented (Mock-Tested)** | Yes | Yes (`chat`, `wake`, partial `gui`) | Unit (7+ tests) | Partially (3 read-only tools in `audit.jsonl`) | `gui` uses CLI `input()` confirmation instead of `request_gui_confirmation()` (**Critical Blocker**) |
| 06 | Windows control | VERIFIED | **Unverified (Implemented, Mock-Tested)** | Yes | Yes (`chat`, `wake`, `gui`) | Unit (mocked `pycaw`/`pyautogui`/`pywinauto`) | No | No live verification of volume, mute, media, window focus/close, clipboard, typing, or power actions |
| 07 | Wake word & VAD | VERIFIED | **Unverified (Implemented, Mock-Tested)** | Yes | Yes (`ravo wake`) | Unit (mocked model/stream) | No | Not connected to `ravo gui`; `StateMachine.EXECUTING` never entered in `run_wake_loop`; `wake` has no way to toggle mute interactively from keyboard while running |
| 08 | Persistent memory | VERIFIED | **Partial** | Yes | Partial (`chat`, `wake`, `gui`, `memory`) | Unit (real SQLite tmp DB) | No | `ConversationStore` and `tool_history` table are **never wired** into CLI or GUI; `format_memories_as_context()` unused |
| 09 | Web research | VERIFIED | **Unverified (Implemented, Mock-Tested)** | Yes | Yes (`chat`, `wake`, `gui`) | Unit (mocked `httpx`/`ddgs`) | No | Live DDGS search and `trafilatura` extraction never evidenced |
| 10 | Browser automation | VERIFIED | **Unverified (Implemented, Mock-Tested)** | Yes | Yes (`chat`, `wake`, `gui`) | Unit (mocked Playwright) | No | `data/browser_profile/` does not exist; no live Playwright Chromium launch evidenced |
| 11 | File intelligence | VERIFIED | **Implemented (Mock/Tmp-Tested)** | Yes | Yes (`chat`, `wake`, `gui`) | Unit (real `tmp_path` PDF/DOCX/XLSX) | No | `privacy.approved_roots` defaults to `[]` (disabled); no deterministic router commands for file search/read |
| 12 | Screen awareness | VERIFIED | **Partial / Unverified** | Yes | Partial (`chat`, `wake`; **missing in `gui`**) | Unit (mocked `mss`/UIA/OCR) | No | **Not registered in `ravo gui`**; Tesseract binary availability not checked in `health` or documented as installed; no vision benchmark |
| 13 | Routines & scheduling | VERIFIED | **Partial / Broken UX** | Yes | Partial (`chat`, `wake`; **missing in `gui`**) | Unit (real SQLite tmp DB) | No | **No background polling loop / no APScheduler** (`check_due()` only runs when explicitly called as a tool); **no way to create/edit/delete routines** (`save_routine()` unused); **not registered in `ravo gui`** |
| 14 | Personality & project context | VERIFIED | **Partial (Disconnected)** | Yes | Partial (`AssistantConfig` only) | Unit (tests unused stores) | No | **`PreferenceStore` and `ProjectStore` are NEVER called** outside `tests/test_personality_context.py`; `build_system_prompt()` always called without `preferences` or `project_context` |
| 15 | PySide6 desktop UI | VERIFIED | **Partial / Broken** | Yes (minimal) | Yes (`ravo gui`) | Only QSS & string formatting tested | No | **Uses CLI `input()` confirmation (`_cli_confirm_tool`)**; dummy `Mute` button; missing `vision`, `scheduler`, `routines`; no visualizer, overlay, hotkey, settings/memory/audit views, single-instance guard, or HTML escaping in `QTextEdit` |
| 16 | Performance optimization | VERIFIED | **Partial** | Docs only | Config default changed | No automated benchmark script | Partially (LLM numbers in `PERFORMANCE.md`) | No benchmark script in `scripts/`; STT, TTS, OCR, vision, and RAM-under-load benchmarks missing |
| 17 | QA & security audit | VERIFIED | **Partial** | Docs only | N/A | `pytest` + `ruff` pass | No | `SECURITY.md` misses `QTextEdit` HTML injection and `gui` CLI-confirmation bug; `TEST_REPORT.md` conflates mocked unit tests with full phase verification |
| 18 | Packaging & startup | VERIFIED | **Partial / Unverified** | Yes (scripts + `dist/Ravo/Ravo.exe`) | Yes (`scripts/build_windows.py`, `manage_startup.py`) | None (no packaging tests) | No | `pyinstaller` not in `pyproject.toml`/`requirements.txt`; relative paths (`data/`, `logs/`, `models/`) break when launched via `HKCU\...\Run` from another CWD; no uninstall script; `Ravo.exe` runtime never verified |

---

## 3. Requirement-to-Implementation Traceability Matrix

| ID | Original Requirement (`context.md` / `ROADMAP.md`) | Implementation Files / Classes / Functions | Status | Connected? | Evidence & Notes |
| :--- | :--- | :--- | :---: | :---: | :--- |
| R-01 | Zero mandatory paid APIs / cloud fallback | `ravo/core/config.py` (`LLMConfig.validate_localhost_only`, `PrivacyConfig.cloud_fallback`) | **Implemented** | Yes | Tested in `tests/test_config.py`. Rejects non-localhost URLs. |
| R-02 | CPU-first, Windows 10/11, Python 3.11, no CUDA/Docker/WSL/admin | `pyproject.toml`, `requirements.txt`, `ravo/core/health.py` (`check_python_version`) | **Implemented** | Yes | Verified on Python `3.11.9`, CPU INT8 Whisper config, ONNX runtime. |
| R-03 | Local Ollama provider, bounded history, streaming, cancellation, fallback, missing-model diagnostics | `ravo/brain/ollama_client.py` (`OllamaProvider.stream_chat`, `chat`, `chat_with_tools`), `ravo/brain/conversation.py` (`ConversationHistory`) | **Partial** | Yes | `stream_chat()` has fallback & streaming; `chat_with_tools()` (the default path in `AssistantOrchestrator`) has **no streaming** and **no `ModelNotFoundError` fallback** to `fallback_model`. |
| R-04 | Central orchestrator with deterministic router & bounded queues | `ravo/core/assistant.py` (`AssistantOrchestrator`), `ravo/core/router.py` (`IntentRouter`) | **Partial** | Yes | Max 3 tool calls & dedup implemented. `router.py` has **duplicated regexes** (lines 25–44 repeated on 45–64). `cli.py` invokes `router.try_handle()` twice on unmatched turns and keeps **two parallel `ConversationHistory` objects** (`history` and `orchestrator.history`). |
| R-05 | Explicit state machine (`IDLE→LISTENING→TRANSCRIBING→THINKING→EXECUTING→SPEAKING→FOLLOW_UP→IDLE`, `ERROR`) | `ravo/core/state.py` (`StateMachine`), `ravo/core/interfaces.py` (`AssistantState`) | **Partial** | Weak | Not used in `AssistantOrchestrator`, `run_chat_loop`, or `gui`. Only used in `run_wake_loop` (`cli.py:720`), where `EXECUTING` is **never entered**. |
| R-06 | Core event bus / events | `ravo/core/events.py` | **Placeholder** | No | Contains only: `"""Placeholder for ravo.core.events (not yet implemented)."""` |
| R-07 | Audio capture in memory, device enumeration, selection, resampling | `ravo/voice/microphone.py` (`list_input_devices`, `resample_audio`, `record_push_to_talk`, `record_vad_utterance`) | **Implemented / Unverified** | Yes | Unit-tested with mocks. Not live-verified in repo evidence. |
| R-08 | Whisper STT (CPU INT8), silence & device error handling | `ravo/voice/stt.py` (`FasterWhisperSTT`, `compute_rms`) | **Implemented / Unverified** | Yes | Unit-tested with mocks. No live STT benchmark in repo. |
| R-09 | Local TTS: Kokoro-ONNX + SAPI fallback, sentence chunks, bounded queue, sanitization, stop | `ravo/voice/tts.py` (`KokoroTTSProvider`, `SapiTTSProvider`, `SpeechSynthesizer`, `sanitize_for_speech`, `split_sentences`), `scripts/setup_kokoro_models.py` | **Partial / Unverified** | Yes | `models/kokoro/` files are **not present on disk**. `_speak_with_fallback()` silently swallows all exceptions (`except Exception: return`). |
| R-10 | Wake word (`openWakeWord` ONNX), Silero VAD, silence detection, follow-up, mute, anti-self-trigger | `ravo/voice/wake_word.py` (`WakeWordDetector`), `ravo/voice/vad.py` (`SileroVAD`, `SilenceDetector`) | **Implemented / Unverified** | CLI only (`ravo wake`) | Half-duplex suppression & cooldown implemented and mock-tested. Not connected to `ravo gui`. No runtime mute hotkey during `ravo wake`. |
| R-11 | Tool registry: typed Pydantic args, risk, timeout, confirmation, reject unknown/extra, max 3 calls, dedup | `ravo/tools/registry.py` (`StrictToolArgs`, `ToolRegistry`), `ravo/tools/executor.py` (`ToolExecutor`), `ravo/security/permissions.py` (`PermissionManager`) | **Implemented** | Yes | Note: `ToolExecutor` calls `executor.shutdown(wait=False, cancel_futures=True)` on timeout, which returns early but cannot forcibly kill a stuck blocking thread. |
| R-12 | Redacted audit logs | `ravo/security/audit.py` (`AuditLogger`, `redact_args`) | **Implemented** | Yes | Logs to relative path `logs/audit.jsonl`. Verified 3 entries on disk. `tool_history` SQLite table is unused. |
| R-13 | Windows control: allowlisted apps, volume, mute, media, windows, clipboard, typing, power | `ravo/tools/applications.py`, `ravo/tools/system.py` | **Implemented / Unverified** | Yes | Mock-tested (`test_windows_control.py`). Sensitive tools confirmation-gated. |
| R-14 | No unrestricted shell, `eval`, `exec`, arbitrary executables, admin escalation | Across `ravo/` | **Implemented** | Yes | Static check confirmed no `shell=True`, `eval(`, `pickle.load`, or Python `exec(` in `ravo/`. Only Qt's `app.exec()`. `subprocess.Popen([exe_path], shell=False)` uses allowlist. |
| R-15 | Persistent memory: SQLite schema migrations, remember/recall/update/forget, FTS5, export | `ravo/memory/database.py` (`MemoryDatabase`, v1/v2), `ravo/memory/retrieval.py` (`MemoryManager`, tools) | **Implemented (Partially Wired)** | Yes (`remember`/`recall`/`update`/`forget`, `memory list/export`) | Persists across restart in tests. No CLI subcommand for `remember`/`forget`/`update`. |
| R-16 | Persistent conversations, messages, preferences, projects, tool history | `ravo/memory/summaries.py` (`ConversationStore`, `PreferenceStore`, `ProjectStore`, `format_memories_as_context`), `ravo/memory/database.py` (`tool_history`) | **Implemented (Unused / Disconnected)** | **No** | **None of these are called anywhere in `cli.py`, `assistant.py`, or `ui/window.py`.** |
| R-17 | Web research: DDGS, httpx, trafilatura, source URLs, HTTP/HTTPS only, SSRF/DNS/redirect blocking, byte/time caps | `ravo/tools/web.py` (`validate_public_http_url`, `fetch_bounded_webpage`, `search_web`) | **Implemented / Unverified** | Yes | Mock-tested. Note: `validate_public_http_url()` resolves DNS separately from `httpx` connection (classic TOCTOU DNS-rebinding residual window, though standard in Python). |
| R-18 | Browser automation: Playwright Chromium, dedicated profile, verified navigation, confirmation | `ravo/tools/browser.py` (`BrowserSession`, `register_browser_tools`) | **Implemented / Unverified** | Yes | Dedicated `data/browser_profile` configured but does not exist yet. No live Chromium test recorded. |
| R-19 | File intelligence: approved roots, symlink resolution, skip secrets, PDF/DOCX/XLSX/text | `ravo/tools/files.py` (`resolve_approved_path`, `search_approved_files`, `read_document_bounded`) | **Implemented** | Yes | Tested with real temp PDF/DOCX/XLSX files. Default `approved_roots: []` means disabled out of the box. |
| R-20 | Screen awareness: UIA → OCR → optional vision, on-demand, visible indicator, no saved screenshots, unload text model | `ravo/vision/capture.py`, `ravo/vision/ocr.py`, `ravo/vision/analyzer.py` (`ScreenAnalyzer`) | **Partial / Unverified** | CLI only (`chat`, `wake`) | **Missing from `ravo gui`**. In-memory capture + indicator + `keep_alive=0` unload implemented. |
| R-21 | Routines & scheduling: APScheduler + SQLite, persistent reminders, missed runs, timezone, dedup, approval | `ravo/automation/scheduler.py` (`ReminderScheduler`), `ravo/automation/routines.py` (`RoutineManager`) | **Partial / Broken UX** | CLI only (`chat`, `wake`) | **No APScheduler and no background polling timer.** `check_due()` only executes if called as a tool. **`save_routine()` is never exposed** to users (no tool/CLI/GUI to create routines). **Missing from `ravo gui`.** |
| R-22 | Personality & configurable preferences/project context | `ravo/brain/prompts.py` (`build_system_prompt`), `ravo/core/config.py` (`AssistantConfig`) | **Partial** | Partial | `AssistantConfig` personality fields are wired. `PreferenceStore` and `ProjectStore` are **not wired** in main app. |
| R-23 | PySide6 desktop HUD: dark theme, cyan accents, amplitude visualizer, chat, overlay, tray, mute, hotkey, memory/settings, activity log, confirmations, single-instance | `ravo/ui/window.py` (`launch_desktop_ui`), `ravo/ui/tray.py` (`create_system_tray`), `ravo/ui/widgets.py` (`DARK_HUD_QSS`, `request_gui_confirmation`) | **Partial / Broken** | Yes (`ravo gui`) | Only basic chat + tray + dummy mute exist. **`request_gui_confirmation` is unused** (`gui` calls `_cli_confirm_tool` using `input()`!). Missing visualizer, overlay, hotkey, memory/settings, activity log, single-instance, and HTML escaping. |
| R-24 | Packaging & startup: one-folder PyInstaller, external models, per-user data dir, opt-in startup, clean uninstall | `scripts/build_windows.py`, `scripts/manage_startup.py`, `Ravo.spec`, `dist/Ravo/Ravo.exe` | **Partial / Unverified** | Scripts only | Uses **relative paths** (`data/`, `logs/`, `models/`) instead of per-user app data dir (`%LOCALAPPDATA%`/`%APPDATA%`). `pyinstaller` missing from dependencies. No uninstall helper. |

---

## 4. Critical Blockers & Prioritized Findings

### P0 — Critical Blockers (Broken or Unsafe Behavior)
1. **GUI confirmation calls terminal `input()` (`ravo/cli.py:1022`):** `ravo gui` wires `PermissionManager(confirm_fn=_cli_confirm_tool)` instead of `request_gui_confirmation()` (`ravo/ui/widgets.py:58`). Launching `Ravo.exe gui` (or login startup) and invoking any medium/high-risk tool (`close_window`, `forget_memory`, `read_clipboard`, `browser_click`, `browser_fill`, `system_power`) will block waiting for stdin or fail.
2. **Relative runtime paths break packaged / login-startup launches:** `MemoryDatabase` (`data/ravo.db`), `AuditLogger` (`logs/audit.jsonl`), `BrowserConfig` (`data/browser_profile`), and `TTSConfig` (`models/kokoro/...`) all rely on the process current working directory rather than a resolved per-user app data directory (`context.md` Section 9 requirement).
3. **Reminders never fire automatically (`ravo/automation/scheduler.py`):** No background loop or scheduler polls `ReminderScheduler.check_due()`. Reminders only trigger if the user or LLM manually calls `check_due_reminders`.

### P1 — High Severity (Major Disconnected / Missing Features)
4. **`ravo gui` is missing core subsystems:** Does not register `vision` (`inspect_screen`), `scheduler` (reminders), or `routines` tools. The GUI `Mute` button only toggles an unconnected local boolean `muted_state["muted"]` (`ravo/cli.py:1028-1033`). No voice input/output in GUI.
5. **Phase 14 & Conversation Persistence are completely disconnected:** `ConversationStore`, `PreferenceStore`, `ProjectStore`, `format_memories_as_context()` (`ravo/memory/summaries.py`), and the `tool_history` table (`ravo/memory/database.py:78`) are never called by `cli.py`, `assistant.py`, or `ui/window.py`.
6. **Routines cannot be created by users:** `RoutineManager.save_routine()` (`ravo/automation/routines.py:43`) has no registered tool, CLI subcommand, or GUI screen.
7. **`OllamaProvider.chat_with_tools()` lacks model fallback & streaming:** When `AssistantOrchestrator` is active (default in `chat`, `wake`, `gui`), a missing primary model raises `ModelNotFoundError` instead of falling back to `fallback_model`, unlike `stream_chat()`.
8. **Missing Kokoro-ONNX model assets:** `models/` is empty. TTS will fail over to Windows SAPI on first run unless the user runs `python scripts/setup_kokoro_models.py`.

### P2 — Medium Severity (Code Quality, Security Hardening, UX)
9. **HTML injection risk in PySide6 chat view (`ravo/ui/window.py:98,106`):** `chat_view.append(f"<b>You:</b> {text}")` and `f"<b>{assistant_name}:</b> {reply}"` interpolate raw text/tool/web output as HTML without `html.escape()`.
10. **Duplicated regex block in `ravo/core/router.py`:** Lines 25–44 are duplicated verbatim on lines 45–64.
11. **Redundant routing & dual histories in `run_chat_loop` (`ravo/cli.py`):** `router.try_handle()` runs in `run_chat_loop` and again inside `orchestrator.handle_turn()` on unmatched input; `history` and `orchestrator.history` are maintained separately.
12. **Silent exception swallowing:**
    - `ravo/voice/tts.py:249-258`: `_speak_with_fallback()` silently swallows all Kokoro and SAPI errors with no log or warning.
    - `ravo/vision/ocr.py:39`: `extract_uia_text()` catches bare `Exception` and returns empty dict with no error detail.
    - `ravo/tools/browser.py:124-137`: `close()` swallows exceptions silently.
    - `ravo/vision/analyzer.py:114-117`: model unload failure silently ignored.
    - `ravo/core/assistant.py:137-138`: malformed JSON tool arguments silently ignored (forwarded as raw string to trigger validation error later).
13. **Missing GUI requirements from `context.md` Section 9:** No audio amplitude visualizer, no overlay window, no global hotkey, no memory/settings/routines UI, no activity/audit log viewer, no single-instance lock.

### P3 — Low Severity (Docs, Packaging Hygiene, Cleanup)
14. **Placeholder module:** `ravo/core/events.py` is a 1-line placeholder.
15. **Model default mismatch across docs:** `context.md` (Sections 4, 5, 7) and `README.md` still state `qwen3:4b` is primary / `qwen3:1.7b` is fallback, while `config.example.yaml`, `ravo/core/config.py`, `PERFORMANCE.md`, and `context.md` Section 15 set `qwen3:1.7b` as primary.
16. **`APScheduler` doc mismatch:** `context.md` Section 4 lists `APScheduler + SQLite`; `APScheduler` is not installed or declared in `pyproject.toml`/`requirements.txt`.
17. **`pyinstaller` missing from dev/optional dependencies** in `pyproject.toml`.
18. **`ravo/core/state.py` `EXECUTING` state unused** in `run_wake_loop` and `AssistantOrchestrator`.
19. **No uninstall script** for Phase 18 clean uninstall (only `manage_startup.py disable`).
20. **Unused variable/mock concern in `test_ui.py`:** `tests/test_ui.py` only asserts hex colors in `DARK_HUD_QSS` and text formatting in `build_confirmation_text`; it never instantiates any Qt widget or tests `launch_desktop_ui`.

---

## 5. Architecture & Constraint Compliance Check

| Constraint | Compliant? | Audit Findings |
| :--- | :---: | :--- |
| Zero mandatory paid runtime APIs | **Yes** | No paid SDKs, API keys, or cloud LLM endpoints found in `pyproject.toml`, `requirements.txt`, or `ravo/`. |
| Local-first & offline-capable core | **Mostly** | LLM locked to localhost. Core tools/memory work offline. Kokoro weights must be downloaded once (`models/` currently empty). Web/browser features require internet as expected. |
| CPU-first, no CUDA/Docker/WSL/admin | **Yes** | Uses `faster-whisper` CPU INT8, ONNX runtime, `HKCU\...\Run` for startup. |
| Typed schemas & deterministic routing | **Yes (Partial coverage)** | All tools use Pydantic `StrictToolArgs(extra="forbid")`. Deterministic router covers 17 intents (missing reminders, routines, files, browser, vision). |
| Security (no shell/eval/exec, untrusted data) | **Mostly** | No arbitrary shell, `eval`, or `exec`. Residual issues: `gui` CLI confirmation bug (P0), `QTextEdit` HTML escaping (P2), DNS TOCTOU window (minor). |

---

## 6. Requirements That Cannot Be Verified (Missing Documentation or Evidence)

1. **Original per-phase development prompts:** Only one generic session prompt and the Phase 01 prompt are recorded in `context.md` Section 11. Individual prompts for Phases 02–18 are not present in the repository, so any micro-requirements specified only in those chat prompts cannot be audited.
2. **Phase 00 environment baseline:** Exact Windows version/build, free M.2 SSD space, installed Ollama version/models, microphone/speaker hardware names, and User env vars (`OLLAMA_MAX_LOADED_MODELS`, `OLLAMA_NUM_PARALLEL`) are claimed in docs but cannot be verified from repo state alone without running environment checks.
3. **Live hardware acceptance tests:** No committed logs/outputs exist for:
   - Microphone capture & `faster-whisper` STT accuracy/latency
   - Kokoro-ONNX or SAPI audio playback & interruption
   - `openWakeWord` false-positive rate / half-duplex echo suppression
   - Live `pycaw` / `pywinauto` / `pyautogui` desktop control
   - Live DDGS / `trafilatura` / Playwright Chromium navigation
   - Live UIA / Tesseract OCR / vision model inspection
   - Live PySide6 window rendering, system tray, and `dist/Ravo/Ravo.exe` launch
4. **Bangla language support:** Listed in `context.md` Section 2 & 13 as optional/to be evaluated; no Bangla STT or TTS verification exists.
5. **License / redistribution review:** `context.md` Sections 4 & 13 require verifying third-party package/model compatibility and licenses before distribution; no license audit document exists.

---

## 7. Recommended Remediation Sequence (Do Not Execute Until Approved)

1. **Fix P0 blockers first:** Wire `request_gui_confirmation` via Qt signals into `ravo gui`, switch runtime paths to a per-user app data dir helper (with portable dev fallback), and add a background reminder check timer/loop.
2. **Connect Phase 14 & memory persistence:** Wire `ConversationStore`, `PreferenceStore`, `ProjectStore`, `format_memories_as_context`, and `tool_history` into `AssistantOrchestrator` / `cli.py` / `gui`, and add `save_routine` tool/CLI support.
3. **Align `ravo gui` parity:** Register vision, scheduler, and routines tools; wire real mic/mute state; escape HTML in `QTextEdit`; add basic settings/memory/audit tabs or dialogs.
4. **Fix `OllamaProvider` & `router.py` cleanup:** Add fallback to `chat_with_tools()`, deduplicate regexes in `router.py`, remove double-routing & dual `ConversationHistory` in `cli.py`, and remove or implement `ravo/core/events.py`.
5. **Execute live verification pass:** Run `RAVO_RUN_LIVE_OLLAMA=1 pytest`, download Kokoro models (or document SAPI default), run live hardware acceptance tests, and record actual outputs in `TEST_REPORT.md` and `PERFORMANCE.md`.
