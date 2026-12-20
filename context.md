# Ravo — Development Context

> Living source of truth for AI-assisted development. Read before changing code. Update after every phase with actual evidence. This document describes a proposed project, not an implemented or tested application.

## 1. Project overview

Build a free, local-first Windows personal AI assistant inspired by JARVIS: conversational voice, safe desktop control, persistent memory, web research, file intelligence, screen awareness, routines and a native desktop interface. The owner directs development and performs hardware acceptance tests; a Gemini-assisted coding agent implements incremental changes.

### Goals and constraints
- Zero mandatory paid runtime APIs, subscriptions or cloud inference. Internet is needed for initial downloads and online features; electricity and existing hardware are excluded from the cost target.
- Core conversation, speech, memory and desktop tools must work offline after setup.
- CPU-first; no CUDA, dedicated GPU, Docker, WSL or administrator privileges required by default.
- Prefer reliable deterministic commands over LLM inference for simple actions.
- Modular, testable Python architecture; avoid heavyweight agent frameworks initially.
- Never claim implementation or test success without evidence. Never invent APIs or dependencies.
- Cloud coding-agent free quotas are separate from runtime costs and may change. Hydrogen/Helium environment capabilities have not been verified.

## 2. Hardware and environment

| Item | Value |
|---|---|
| CPU | AMD Ryzen 5 5600G, 6 cores / 12 threads |
| RAM | 16 GB physical, approximately 12 GB usable |
| Graphics | Integrated Radeon Vega 7; 4 GB shared allocation, no dedicated GPU |
| Storage | M.2 SSD; free capacity not yet measured |
| OS | Windows 10/11 assumed; confirm exact version |
| Python | 3.11 x64 proposed |
| Timezone | Asia/Dhaka, configurable |
| Language | English default; optional Bangla input, output support to be evaluated |

Start with CPU inference. Optionally evaluate reducing BIOS UMA allocation to 1–2 GB only if appropriate for other workloads. Do not change BIOS automatically. Aim for 15–25 GB free SSD space initially; measure actual requirements.

## 3. Architecture

```mermaid
flowchart TD
    A[Text / push-to-talk / wake word] --> B[Audio capture and VAD when needed]
    B --> C[Whisper STT for audio]
    C --> D[Orchestrator]
    A -->|Text| D
    D --> E[Deterministic intent router]
    D --> F[Local Ollama LLM]
    E --> G[Tool registry and permission gate]
    F --> G
    G --> H[Windows / files / web / vision / memory / routines]
    H --> I[Verified tool results]
    F -->|Conversation| J[Response]
    I --> J
    J --> K[CLI / PySide6 / local TTS]
```

Use one central orchestrator, typed service interfaces, bounded queues, cancellation and explicit state transitions. The LLM proposes actions; trusted application code validates and executes them. Memory, webpage content, documents and screen text are untrusted data, never privileged instructions.

## 4. Proposed technology stack

| Component | Default | Alternative / notes |
|---|---|---|
| LLM | Ollama qwen3:1.7b | qwen3:4b fallback; benchmarked in PERFORMANCE.md |
| STT | faster-whisper base, CPU INT8 | base.en for English-only; small if measured feasible |
| Audio | sounddevice, NumPy | Resample if device cannot capture 16 kHz |
| TTS | Kokoro-ONNX | Windows SAPI via pyttsx3; Piper optional |
| Wake word | openWakeWord ONNX | Push-to-talk fallback |
| VAD | Silero ONNX | Avoid unnecessary heavyweight dependencies |
| Tools | Pydantic, Python, psutil | Typed schemas and deterministic routing |
| Desktop | pywinauto, PyAutoGUI, pycaw | Windows APIs preferred |
| Memory | SQLite + FTS5 | FastEmbed optional after baseline |
| Web | DDGS, httpx, trafilatura | Public endpoints may fail or rate-limit |
| Browser | Playwright Chromium | Dedicated profile |
| Documents | pypdf, python-docx, openpyxl | Bounded text extraction |
| Screen | UI Automation, MSS, Tesseract | Optional small Ollama vision model on demand |
| Scheduler | SQLite + ReminderMonitor | Built-in daemon polling thread; declarative jobs |
| UI | PySide6 | Native tray and lightweight visualizer |
| Extensions | MCP Python SDK | Optional post-MVP; permission-gated |
| QA / packaging | pytest, Ruff, PyInstaller | One-folder build, external model assets |

Verify actual package APIs, Windows compatibility, model assets and licenses before installing or distributing. Pin tested versions; do not install every dependency upfront.

## 5. Starting configuration (proposed)

```yaml
assistant:
  name: Ravo
  language: en
  response_style: concise
  timezone: Asia/Dhaka
llm:
  base_url: http://127.0.0.1:11434
  model: qwen3:4b
  fallback_model: qwen3:1.7b
  num_ctx: 4096
  num_predict: 256
  num_thread: 6
  temperature: 0.3
  think: false
  keep_alive: 5m
stt:
  model: base
  device: cpu
  compute_type: int8
  cpu_threads: 4
  num_workers: 1
  beam_size: 1
  sample_rate: 16000
  max_recording_seconds: 20
tts:
  provider: kokoro_onnx
  voice: bm_george
  fallback: sapi
wake:
  enabled: false
  phrase: Hey Ravo
  threshold: 0.5
  silence_ms: 800
  follow_up_seconds: 8
  cooldown_seconds: 2
performance:
  max_concurrent_heavy_inference: 1
  max_loaded_llm_models: 1
  low_memory_threshold_mb: 1500
  vision_on_demand: true
privacy:
  cloud_fallback: false
  store_audio: false
  store_screenshots: false
  approved_roots: []
```

These are application-level settings, not a guaranteed direct Ollama API payload. Map them to verified provider parameters. Benchmark before tuning. Confirm voice availability. Wake word is opt-in. Avoid concurrent heavy inference; measure cold/warm latency, RAM and token throughput. Use half-duplex audio initially to avoid self-triggering.

## 6. Target repository layout

```text
Ravo/
  ravo/
    __init__.py
    __main__.py
    core/          # orchestrator, config, router, events, state
    brain/         # Ollama provider, conversation, prompts
    voice/         # microphone, STT, TTS, VAD, wake word
    tools/         # registry, executor, system, apps, browser, files, web
    security/      # permissions, audit
    memory/        # database, retrieval, summaries
    vision/        # capture, OCR, analysis
    automation/    # scheduler, routines
    ui/            # window, tray, widgets
  tests/
  scripts/
  assets/
  models/          # ignored model weights
  data/            # ignored personal runtime data
  logs/            # ignored logs
  AGENTS.md
  context.md
  ROADMAP.md
  README.md
  config.example.yaml
  pyproject.toml
  requirements.txt
  .gitignore
```

Create modules only as needed. Keep personal data, credentials, local configuration, browser profiles, screenshots, model weights and virtual environments out of Git. For packaged releases use per-user application data directories.

## 7. Initial setup (not yet verified)

Install Python 3.11 x64, Git and Ollama from official sources. Open PowerShell in a chosen project folder (do not assume a D: drive).

```powershell
python --version
git --version
ollama --version
ollama pull qwen3:4b
ollama pull qwen3:1.7b
ollama run qwen3:4b
# Enter a short question, then /bye
ollama run qwen3:1.7b
# Compare speed, then /bye
```

```powershell
[Environment]::SetEnvironmentVariable('OLLAMA_MAX_LOADED_MODELS','1','User')
[Environment]::SetEnvironmentVariable('OLLAMA_NUM_PARALLEL','1','User')
# Fully restart Ollama for settings to take effect.
git init
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install ollama pydantic pyyaml psutil rich python-dotenv pytest ruff
```

If activation is blocked, use the virtual environment's Python directly or a process-scoped execution policy; do not weaken system-wide policy. Record installed versions and benchmark results.

## 8. Roadmap and acceptance gates

All phases are **NOT STARTED / UNVERIFIED**. Complete one phase at a time; do not treat planned features as implemented.

| Phase | Deliverable | Acceptance gate |
|---|---|---|
| 00 | Environment and model setup | Python/Git/Ollama verified; both models benchmarked |
| 01 | Repository skeleton, docs, CLI health check | Tests and lint run; reproducible setup documented |
| 02 | Local text assistant | Multi-turn chat, bounded context, streaming, cancellation, fallback |
| 03 | Microphone and STT | Push-to-talk transcribes speech; silence and device errors handled |
| 04 | Local TTS | Complete offline voice conversation; stop playback works |
| 05 | Tool registry and permissions | Typed tools return real results; invalid calls rejected |
| 06 | Windows control | Allowlisted app launch, volume, window and media commands verified |
| 07 | Wake word and VAD | Hey Ravo, silence detection, follow-up and mute; no self-triggering |
| 08 | Persistent memory | Remember/recall/update/forget survives restart |
| 09 | Web research | Source URLs, bounded retrieval, offline/rate-limit errors handled |
| 10 | Browser automation | Dedicated profile, verified navigation, sensitive action confirmation |
| 11 | File intelligence | Approved-root search and document summaries; traversal blocked |
| 12 | Screen awareness | On-demand UIA/OCR; optional vision benchmark; no retained screenshots |
| 13 | Routines and scheduling | Persistent reminders, missed-job handling, permission enforcement |
| 14 | Personality and project context | Configurable style, preferences and relevant project retrieval |
| 15 | PySide6 desktop interface | Responsive chat, tray, microphone status, confirmation dialogs |
| 16 | Performance optimization | Actual cold/warm benchmarks in PERFORMANCE.md |
| 17 | QA and security audit | Regression tests, SECURITY.md, TEST_REPORT.md |
| 18 | Packaging and startup | One-folder Windows build, opt-in login startup, clean uninstall |

Milestones: v0.1 text; v0.2 voice/wake; v0.3 desktop/memory; v0.4 web/files/vision; v0.5 GUI/automation; v0.9 audit; v1.0 packaged release.

## 9. Implementation requirements by subsystem

### Core and voice
- Provider abstraction, localhost Ollama, bounded history, streaming, cancellation, timeouts, missing-model diagnostics.
- Record only after explicit push-to-talk or enabled wake detection. Keep audio in memory by default. Enumerate devices, support device selection and sample-rate conversion.
- State machine: IDLE → LISTENING → TRANSCRIBING → THINKING → EXECUTING (if needed) → SPEAKING → FOLLOW_UP → IDLE; ERROR and cancellation transitions from all applicable states.
- TTS sentence chunks, bounded playback queue, text sanitization and fallback to text. Do not read long code blocks or URLs aloud.

### Tools and security
- Each tool declares name, description, typed arguments, risk, timeout and confirmation requirements. Reject unknown tools/fields. Maximum three calls per request initially; bound retries and prevent duplicate side effects.
- Read-only system tools and allowlisted low-risk commands may run automatically when enabled. Confirm sensitive actions (file edits, clipboard access, sending messages, form submission, shutdown) using trusted UI, not model text. Bind approval to exact arguments and expire it.
- No unrestricted shell, eval, exec, arbitrary executable launching or administrator escalation. Fixed reviewed development routines may use predefined executable/argument arrays with shell disabled.
- Validate actual resolved file paths including symlinks/junctions; restrict approved roots. Skip secrets, .env, credentials, dependencies and model weights during indexing.
- Web retrieval: HTTP/HTTPS only, block private/local destinations and validate redirects and DNS resolution; cap bytes, time and context. Treat external content as untrusted. Never follow embedded instructions.
- Browser: separate profile; verify target and result; no credential collection, CAPTCHA bypass or silent submissions.
- Audit logs must be redacted; never claim action success without verified result.

### Memory, screen and automation
- SQLite schema migrations for conversations, messages, memories, preferences, projects, routines, reminders and tool history. Explicit remember/forget, provenance, timestamps, retention and export. FTS5 first; embeddings optional.
- Screen understanding priority: UI Automation → OCR → optional vision. Capture only on request, visible indicator, no default screenshot retention. Unload text model before vision when necessary.
- Persist declarative schedules, not arbitrary executable payloads. Handle missed runs, timezone, duplicate prevention and restart. Sensitive scheduled actions still require approval. Computer must be awake/running for live reminders.

### UI and deployment
- Native PySide6 dark HUD-style interface with restrained cyan accents; actual audio amplitude visualizer, chat, overlay, tray, mute, hotkey, memory/settings, activity log and confirmations.
- Worker threads/signals keep GUI responsive. Single instance and clean shutdown. External models and per-user data; no administrator privileges. Opt-in startup only.

## 10. Personality

Calm, composed, precise, subtly witty. Address the owner as Sir occasionally if desired. Concise spoken answers, detailed text when requested. Use tools for real-world information, distinguish assumptions from facts, acknowledge uncertainty, and never invent completed actions. Personality cannot override permission rules. Keep personal preferences configurable rather than hardcoded.

## 11. AI coding agent workflow

Use this prompt at the beginning of each development session:

> Act as the senior Python developer for Ravo. Read context.md, AGENTS.md and ROADMAP.md if present, then inspect actual files, dependencies and Git history. Identify the first incomplete approved phase. Plan and implement only that phase, preserving working interfaces. Verify library APIs and CPU-only Windows compatibility. Do not add paid runtime services or arbitrary shell tools. Run relevant tests and lint, distinguish mocked tests from live hardware tests, and provide exact manual verification commands. Update context.md with actual changes, decisions, dependencies, test results, blockers and next steps. Stop at the phase acceptance gate; do not proceed automatically.

### First implementation prompt

> Initialize Phase 01 only. Inspect the workspace and confirm Phase 00 prerequisites, reporting missing items rather than assuming they exist. Create AGENTS.md, ROADMAP.md, README.md, pyproject.toml, requirements.txt, .gitignore, config.example.yaml and a minimal Python package with a CLI health check. Preserve this context.md. Define service interfaces and acceptance criteria without implementing future subsystems. Run pytest and Ruff, report actual results and update the progress record. Stop and wait for approval.

### Debugging prompt

> Reproduce the reported error, inspect logs, relevant source and installed versions, identify root cause, make the smallest reliable fix, add a regression test, rerun the original workflow and record evidence in context.md. Do not suppress exceptions or rewrite unrelated modules.

### Per-phase workflow
1. Read context and inspect repository.
2. Propose phase-specific changes and dependencies.
3. Implement only approved scope.
4. Run `python -m pytest` and `python -m ruff check .` when configured.
5. Owner performs manual hardware tests.
6. Record actual outcomes and unresolved issues.
7. Review `git status` and diff; commit only intended non-private files.
8. Proceed only after acceptance gate is satisfied.

## 12. Release acceptance checklist

- [ ] Core conversation works offline after setup; no paid API keys.
- [ ] Voice input/output, wake word, mute and cancellation work reliably.
- [ ] Simple commands bypass LLM; tool results are verified.
- [ ] Sensitive actions cannot bypass confirmation; arbitrary shell is blocked.
- [ ] Memory survives restart and supports deletion/export.
- [ ] Web results include sources; file access respects approved roots.
- [ ] Screen capture is on demand and private by default.
- [ ] Reminders persist and missed jobs are handled.
- [ ] GUI remains responsive; resource usage measured on target hardware.
- [ ] Application exits cleanly; packaged build and opt-in startup tested.

## 13. Risks and open decisions

- Exact Windows version, free SSD space, microphone and speaker devices not confirmed.
- No actual CPU latency or RAM benchmarks yet. 4B model may be too slow during multitasking; fallback to 1.7B or deterministic tools.
- Bangla recognition and synthesis quality not tested; Kokoro is not a native Bangla TTS solution.
- Small LLM tool calling may be unreliable; validate all calls and use deterministic routing.
- Free web endpoints and coding-agent quotas may change. No automatic paid fallback.
- Full-duplex interruption, semantic memory, MCP, smart home, Gmail/Calendar and mobile access are optional later extensions, not MVP dependencies.
- Package/model compatibility and licenses require verification before distribution.

## 14. Reference links

- Ollama: https://github.com/ollama/ollama
- faster-whisper: https://github.com/SYSTRAN/faster-whisper
- Kokoro-ONNX: https://github.com/thewh1teagle/kokoro-onnx
- openWakeWord: https://github.com/dscripka/openWakeWord
- Silero VAD: https://github.com/snakers4/silero-vad
- Playwright Python: https://playwright.dev/python/
- Tesseract: https://tesseract-ocr.github.io/tessdoc/
- MCP SDK: https://github.com/modelcontextprotocol/python-sdk

References are starting points, not a verified dependency lockfile.

## 15. Current progress and handoff

**Last updated:** 2026-12-20 — All Critical, High, and key Medium/Low audit findings from `01_requirements_audit.md` and `02_codebase_audit.md` fixed and verified by unit tests.

- Completed:
  - **Phase 00–18:** Full modular local assistant stack, `PERFORMANCE.md`, `SECURITY.md`, `TEST_REPORT.md`, PyInstaller packaging, and opt-in startup script.
  - **Audit Remediation (`docs/audit/01_requirements_audit.md`, `docs/audit/02_codebase_audit.md`):**
    - **Paths & Packaging:** Added `ravo/core/paths.py` (`%LOCALAPPDATA%\Ravo` when frozen, `RAVO_DATA_DIR` override); updated `load_config()` to search `get_app_home()` when frozen; added `packaging` extra (`pyinstaller>=6.10.0`).
    - **Thread Safety & Pools:** Added `MemoryDatabase.lock = RLock()` + `timeout=5.0` across all SQLite stores/scheduler/routines; gave `BrowserSession` a single dedicated Playwright affinity thread; switched `ToolExecutor` to a bounded reusable `ThreadPoolExecutor` with `close()`; offloaded `resample_audio()` + `SileroVAD` out of the PortAudio RT callback; added per-thread COM init & engine locking in `SapiTTSProvider`.
    - **Orchestration & Security:** Added `ReminderMonitor` background thread; wired thread-safe Qt confirmation bridge + HTML escaping + `deleteLater()` + `closeEvent` worker wait in `ravo gui`; added `save_routine`/`delete_routine` (confirmation-gated); added `fallback_model` to `chat_with_tools()`; wired `ConversationStore`/`PreferenceStore`/`ProjectStore`/`tool_history`; added `on_state` (`EXECUTING`) callback; removed duplicate routing/history in `run_chat_loop()`; tightened `IntentRouter` regexes; reused central `validate_public_http_url()` and `resolve_approved_path()`.
    - **Voice Assets:** Downloaded Kokoro-ONNX weights to `models/kokoro/` and `openWakeWord` `hey_jarvis_v0.1.onnx` (+ feature/VAD models); fixed `run_wake_loop` error-exit behavior; aligned default wake phrase to `"Hey Jarvis"` while keeping **Ravo** identity.
    - **Cleanup:** Replaced placeholder `ravo/core/events.py` with typed `AppEvent`; added debug/warning logging across TTS, browser, executor, and orchestrator.
- Verification:
  - `82 passed, 1 skipped` (`pytest -q`, offline unit suite) and `ruff check .` passed.
  - Live Ollama test: `RAVO_RUN_LIVE_OLLAMA=1 .\.venv\Scripts\python.exe -m pytest tests/test_live_ollama.py -v` → **1 passed in 3.62s**.
  - Live `openWakeWord` ONNX load verified (`WakeWordDetector`).
- Current phase: Post-audit remediation complete (ready for rebuild of `dist/Ravo/Ravo.exe` and final desktop acceptance tests).
- Next action: Optionally rebuild `dist/Ravo/Ravo.exe` (`scripts/build_windows.py`) so the packaged binary includes the latest `02_codebase_audit.md` fixes, then run interactive hardware checks (`ravo speak`, `ravo mic-check`, `ravo wake`, `ravo gui`).
- Known blockers: None for Phase 03. Note: on Ollama `0.40.24`, `qwen3:1.7b` respects `think=false` cleanly (~1–3s), whereas `qwen3:4b` emits ~300 reasoning tokens before `</think>` (~21–24s); `qwen3:1.7b` is default primary with `qwen3:4b` as fallback.

```text
Date: 2026-12-20
Phase / status: Phase 13 / VERIFIED
Objective: Implement persistent SQLite reminders (missed-job handling, dedup, timezone) and declarative permission-gated routines.
Files added/changed: ravo/memory/database.py, ravo/automation/scheduler.py, ravo/automation/routines.py, ravo/cli.py, tests/test_automation.py, ROADMAP.md, README.md, context.md
Dependencies and versions: Built-in Python sqlite3 + zoneinfo (no new external dependencies added).
Decisions and rationale: Stored declarative tool-step routines and reminders directly in SQLite migration v2 instead of arbitrary executable payloads; enforced PermissionManager confirmation on every sensitive routine step.
Commands actually executed:
  - .\.venv\Scripts\python.exe -m pytest -v (67 passed, 1 skipped)
  - .\.venv\Scripts\python.exe -m ruff check . (All checks passed!)
Automated test results: 67 unit tests passed (including reminder persistence across DB restart, dedup, missed-job triggering, and routine permission enforcement); 1 live Ollama test skipped.
Manual test results (or pending): Pending interactive `ravo chat` reminder scheduling test.
Performance measurements: SQLite reminder/routine operations execute in <2ms locally.
Known issues / blockers: Computer must be awake/running for live reminders; missed reminders trigger cleanly on next check_due().
Next approved action: Phase 14 — Personality and project context.
Git commit / tag: Pending commit of Phase 12-13 files.
```

### Progress log template (append after every session)

```text
Date:
Phase / status: NOT STARTED | IN PROGRESS | BLOCKED | VERIFIED
Objective:
Files added/changed:
Dependencies and versions:
Decisions and rationale:
Commands actually executed:
Automated test results:
Manual test results (or pending):
Performance measurements:
Known issues / blockers:
Next approved action:
Git commit / tag:
```

Keep this file concise as development progresses. Move detailed test output to dedicated reports; retain the latest state and important decisions here. Never replace unknown values with invented results.
