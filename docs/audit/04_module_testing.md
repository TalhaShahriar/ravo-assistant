# RAVO Automated Module Testing Report (`04_module_testing.md`)

**Report Date:** 2026-12-20  
**Test Framework:** `pytest 9.2.0` (Python `3.11.9` x64)  
**Linter:** `ruff 0.17.8`  
**Production Code Modified:** None (only new gap-closure test file `tests/test_edge_cases_and_audit.py` was added).

---

## 1. Exact Commands & Actual Results

| Check | Exact Command | Actual Result |
| :--- | :--- | :--- |
| **Full automated test suite** | `.\.venv\Scripts\python.exe -m pytest -v` | **`90 passed, 1 skipped, 2 warnings in 3.78s`** |
| **Linter** | `.\.venv\Scripts\python.exe -m ruff check .` | **`All checks passed!`** |
| **Coverage check** | `coverage` / `pytest-cov` check | **Not installed** (not installed unasked; line/branch % cannot be measured without `coverage` or `pytest-cov`) |
| **Live Ollama integration (earlier this session)** | `$env:RAVO_RUN_LIVE_OLLAMA='1'; .\.venv\Scripts\python.exe -m pytest tests/test_live_ollama.py -v` | **`1 passed in 3.62s`** (real local Ollama `qwen3:1.7b`) |

### Failed Tests
- **0 failed** in the full offline run (`90 passed, 1 skipped`).

### Skipped Tests
- `tests/test_live_ollama.py::test_live_ollama_chat_roundtrip` — skipped when `RAVO_RUN_LIVE_OLLAMA != 1` (sandbox blocks localhost connections; passes outside sandbox against live Ollama).

### Non-Blocking Warnings
- `urllib3/contrib/socks.py:50`: `DependencyWarning` (optional `PySocks` not installed).
- `pywinauto/__init__.py:80`: `UserWarning: Revert to STA COM threading mode` during mocked import in `test_ten_plus_windows_commands_execute_with_mocks`.

---

## 2. Module-by-Module Test Coverage Matrix

| Module / Capability | Test File(s) | Test Count | Type (Real vs. Mocked) | What Is Covered |
| :--- | :--- | :---: | :---: | :--- |
| **Configuration loading** | `test_config.py`, `test_paths.py`, `test_edge_cases_and_audit.py` | 9 | **Real** (temp YAML + env vars) | Defaults, example YAML, missing/invalid file, localhost-only URL, empty YAML, numeric bounds (`num_ctx`, `temperature`), frozen `get_app_home()` config & data paths |
| **App init & CLI health** | `test_health.py`, `test_edge_cases_and_audit.py` | 5 | **Mixed** (real CLI/psutil, mocked Ollama) | `build_parser()`, `main(['health','--no-ollama','--json'])`, `AppEvent`, Ollama reachable/unreachable |
| **Intent classification & routing** | `test_tools_and_permissions.py`, `test_edge_cases_and_audit.py` | 3 | **Real** (deterministic regex + real system tools) | Time/CPU/RAM routing, question false-positive rejection, empty/whitespace/`>120` char boundaries, volume clamping (`0`–`100`) |
| **LLM request & response** | `test_brain.py`, `test_live_ollama.py` | 10 + 1 | **Mocked** (10) / **Real Ollama** (1 skipped in offline run) | Streaming, metrics, `fallback_model` on both `stream_chat` and `chat_with_tools`, explicit missing model, unreachable, timeout, cancellation, `think=false` stripping |
| **Speech-to-text (STT)** | `test_voice_stt.py` | 12 | **Mocked** (`WhisperModel`, `sounddevice`) | Protocol compliance, silence skip, segment joining, error wrapping, `devices`/`listen`/`mic-check`/`chat --voice` CLI flows |
| **Text-to-speech (TTS)** | `test_voice_tts.py` | 7 | **Mocked** (`Kokoro`, `pyttsx3`, `sounddevice`) | Markdown/code/URL sanitization, sentence splitting, missing model error, in-memory playback, SAPI fallback, silent fallback, stop/cancel |
| **Audio recording & resampling** | `test_voice_stt.py`, `test_edge_cases_and_audit.py` | 4 | **Real** NumPy + **Mocked** `InputStream` | Resampling downsample, invalid sample rates (`0`, `-1`), empty array, permission denied, queued VAD chunk consumption & silence stop |
| **Wake word & push-to-talk** | `test_wake_and_vad.py` | 5 | **Mocked** (`openWakeWord`, `SileroVAD`) | `StateMachine` valid/invalid transitions, VAD + `SilenceDetector`, mute/cooldown/half-duplex suppression, clean exit on `WakeWordError` |
| **Conversation management** | `test_brain.py`, `test_chat_cli.py`, `test_memory.py` | 5 | **Real** (in-memory & SQLite tmp DB) | `ConversationHistory` turn/char bounds, CLI multi-turn/model-switch/Ctrl+C, `ConversationStore` + `AssistantOrchestrator` persistence |
| **Persistent memory** | `test_memory.py`, `test_edge_cases_and_audit.py` | 4 | **Real** SQLite + FTS5 (`tmp_path`) | Restart persistence, FTS5 CRUD, JSON export, router + permission gate, empty input rejection, missing ID update, **4-thread concurrent stress test** (`MemoryDatabase.lock`) |
| **Tool registry & execution** | `test_tools_and_permissions.py`, `test_edge_cases_and_audit.py` | 7 | **Real** `ToolRegistry` / `ToolExecutor` | Unknown tool, extra/invalid Pydantic fields, non-dict args, handler exception, timeout, cancellation, max 3 calls & dedup, `EXECUTING` state callback |
| **Permission enforcement** | `test_tools_and_permissions.py`, `test_automation.py`, `test_windows_control.py`, `test_ui.py` | 5+ | **Real** `PermissionManager` | Blocks unconfirmed `MEDIUM`/`HIGH` tools, `set_confirm_fn()` swap, routine step enforcement |
| **Windows desktop actions** | `test_windows_control.py` | 4 | **Mocked** (`pywinauto`, `pycaw`, `pyautogui`, `pyperclip`, `validate_public_http_url`) | Allowlist enforcement, unsafe chars blocked, 10+ commands, sensitive tool confirmation, approved-root traversal blocking |
| **File operations** | `test_files.py` | 2 | **Real** `tmp_path` PDF/DOCX/XLSX/text | Approved-root search, symlink/traversal blocking, secret exclusion, bounded PDF/DOCX/XLSX extraction |
| **Web research & browser** | `test_web_research.py`, `test_browser.py` | 6 | **Mocked** (`httpx`, `ddgs`, Playwright) | SSRF private/local/DNS-rebinding blocking, redirect hop re-validation, byte/char cap, dedicated profile, confirmation gating, **single affinity thread verification** |
| **Screen awareness** | `test_vision.py` | 2 | **Mocked** (`mss`, UIA, Tesseract) | In-memory PIL capture, UIA → OCR fallback, missing Tesseract error handling, zero retained screenshots |
| **Routines & scheduling** | `test_automation.py` | 4 | **Real** SQLite (`tmp_path`) | Restart persistence, dedup, missed-job triggering, `ReminderMonitor` daemon firing & clean stop, confirmation-gated `save_routine` / `delete_routine` |
| **GUI state & helpers** | `test_ui.py` | 3 | **Real** pure helpers (no Qt event loop) | Dark HUD QSS, confirmation text, `format_chat_line()` HTML escaping & `<br>` preservation, `PermissionManager.set_confirm_fn()` |
| **Error handling & logging** | `test_tools_and_permissions.py`, `test_edge_cases_and_audit.py` | 3 | **Real** `tmp_path` JSONL file | Redaction of `api_key`/secrets, disk JSONL append, `history_recorder` failure isolation |

**Total:** **91 collected** (`90 passed`, `1 skipped` offline; live Ollama passed separately).

---

## 3. Untested Functionality (Requires Live Hardware, Display, or Extra Tooling)

1. **Line / branch coverage percentage:** `pytest-cov` / `coverage` is not installed in `.venv` (can be added with `pip install pytest-cov` if desired).
2. **Real hardware audio I/O:** Live microphone capture (`ravo mic-check`), live Kokoro-ONNX / SAPI speaker output (`ravo speak`), and live room-audio wake-word false-positive rate (`ravo wake`).
3. **Real Windows GUI & tray:** Rendering `QMainWindow`, `QSystemTrayIcon`, `QThread` `_Worker`, modal `QMessageBox` confirmation dialog, and `closeEvent` on a live desktop (`ravo gui` / `dist\Ravo\Ravo.exe gui`).
4. **Real Playwright Chromium & live web:** Launching dedicated `data/browser_profile/` Chromium and live `ddgs` / `trafilatura` retrieval.
5. **Real Tesseract OCR & Windows UIA:** Capturing a live window and running `C:\Program Files\Tesseract-OCR\tesseract.exe` via `inspect_screen`.
6. **Real `pycaw` / `pywinauto` / `pyautogui`:** Volume, mute, media keys, window focus/minimize/close, clipboard, and power actions.
7. **Packaged `dist\Ravo\Ravo.exe` full workflow:** Only `--version` and `health --no-ollama` were smoke-tested; `dist\Ravo\Ravo.exe` has not yet been rebuilt after the `02_codebase_audit.md` fixes.
