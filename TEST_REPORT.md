# Ravo — Test Report (`TEST_REPORT.md`)

**Report date:** 2026-12-20

## Automated Verification Results

| Check | Command | Result |
| :--- | :--- | :--- |
| **Unit & regression suite** | `.\.venv\Scripts\python.exe -m pytest -q` | **69 passed, 1 skipped** (3.72 s) |
| **Linter** | `.\.venv\Scripts\python.exe -m ruff check .` | **All checks passed!** |
| **Static security scan** | `Select-String "shell=True\|eval\(\|exec\(\|pickle\.load"` | 0 unsafe matches (only Qt `app.exec()`) |

## Skipped / Hardware-Dependent Tests
- `tests/test_live_ollama.py::test_live_ollama_chat_roundtrip` — skipped unless `RAVO_RUN_LIVE_OLLAMA=1` with local Ollama running (previously verified live: **1 passed in 2.90 s** on `qwen3:1.7b`).
- Live microphone STT (`ravo mic-check`, `ravo chat --voice`), Kokoro-ONNX/SAPI playback (`ravo speak`), wake word (`ravo wake`), desktop window control, Playwright live navigation, and PySide6 window rendering (`ravo gui`) are covered by mocked unit tests and documented for owner hardware acceptance testing.

## Known Non-Blocking Warnings
- `urllib3` SOCKS `DependencyWarning` (optional `PySocks` not installed; not required).
- `pywinauto` COM STA threading warning during mocked test import.
