# RAVO Environment, Dependency & Hardware Audit (`03_environment_audit.md`)

**Audit Date:** 2026-12-20  
**Automation Script:** [diagnose_environment.py](file:///i:/WEB%20APP/Real/Ravo/scripts/diagnose_environment.py)  
**Constraint Compliance:** Read-only audit. No models installed, no dependencies upgraded, no system settings modified.

---

## 1. Executive Summary

RAVO's software stack is **fully CPU-first, free, and dependency-clean** (`pip check`: no broken requirements; zero CUDA/PyTorch/TensorFlow/JAX bloat; zero mandatory paid APIs). Live Ollama (`qwen3:1.7b`, `qwen3:4b`), Kokoro-ONNX weights, `openWakeWord` (`hey_jarvis`), Silero VAD, audio devices, and PySide6 are all present.

However, the audit found **1 Critical Hardware/Storage Blocker** and **2 Missing/Optional Runtime Items**:
1. **CRITICAL — Critically low disk space on `C:\` (`0.4 GB free`) and low space on `I:\` (`2.5 GB free`)** — well below the `15–25 GB` recommended in `context.md`.
2. **MISSING — Tesseract OCR binary (`tesseract`) is not on `PATH`** — OCR fallback in `ravo/vision/ocr.py` will fail until Tesseract is installed or `vision.tesseract_cmd` is configured.
3. **CLEANUP — Duplicated Playwright Chromium caches** (`chromium-1228` and `chromium-1260` both present under `%LOCALAPPDATA%\ms-playwright`), consuming unnecessary space on the nearly full `C:\` drive.

---

## 2. Measured Hardware & OS Baseline

| Item | Target (`context.md`) | Actual Measured Value | Status |
| :--- | :--- | :--- | :---: |
| **OS** | Windows 10/11 64-bit | `Windows-10-10.0.26300-SP0` (Windows 11) | **PASS** |
| **CPU** | AMD Ryzen 5 5600G (6C/12T) | `AMD64 Family 25 Model 80 Stepping 0, AuthenticAMD`, **6 physical / 12 logical** | **PASS** |
| **RAM** | 16 GB physical (~12 GB usable) | **11.80 GB usable** / **3.76 GB available** (`68.1%` used at audit time) | **PASS (Watch)** |
| **GPU / CUDA** | Integrated Radeon Vega 7 (no CUDA) | CPU-only `onnxruntime` (`AzureExecutionProvider`, `CPUExecutionProvider`); no `torch`/`tensorflow`/`jax` | **PASS** |
| **Disk `C:\`** | 15–25 GB free recommended | **`0.4 GB free` / `112.2 GB total`** | **FAIL (CRITICAL)** |
| **Disk `I:\`** | 15–25 GB free recommended | **`2.5 GB free` / `214.8 GB total`** | **WARN (LOW)** |
| **Python** | 3.11 x64 | **`3.11.9` (64-bit)** at `I:\WEB APP\Real\Ravo\.venv\Scripts\python.exe` | **PASS** |
| **Virtualenv** | Active `.venv` | `In venv: True` (`prefix=I:\WEB APP\Real\Ravo\.venv`) | **PASS** |

> **RAM Note:** With `3.76 GB` currently available while editing/running background apps, prefer `qwen3:1.7b` (`1.36 GB`) over `qwen3:4b` (`2.50 GB`).

---

## 3. Dependency & Import Verification

All **28** checked packages imported cleanly with **`No broken requirements found`** from `pip check`:

| Package | Installed Version | Import | Notes |
| :--- | :--- | :---: | :--- |
| `ollama` | `0.6.5` | OK | Localhost client |
| `pydantic` | `2.14.4` | OK | Typed schemas |
| `PyYAML` | `6.0.5` | OK | Config loading |
| `psutil` | `7.2.2` | OK | System metrics |
| `rich` | `15.0.0` | OK | CLI UI |
| `python-dotenv` | `1.2.4` | OK | Env loading |
| `faster-whisper` | `1.2.1` | OK | CPU INT8 STT + bundled Silero VAD ONNX |
| `sounddevice` | `0.5.6` | OK | Mic/speaker PortAudio |
| `numpy` | `2.4.6` | OK | Audio array math |
| `soundfile` | `0.14.0` | OK | Audio I/O |
| `kokoro-onnx` | `0.6.1` | OK | Local TTS |
| `pyttsx3` | `2.99` | OK | Windows SAPI fallback |
| `PyAutoGUI` | `0.9.54` | OK | Media/typing control |
| `pywinauto` | `0.6.9` | OK | UIA / window control (emits COM STA warning on import) |
| `pycaw` | `20260927` | OK | Master volume / mute |
| `comtypes` | `1.5.0` | OK | Windows COM |
| `pyperclip` | `1.11.0` | OK | Clipboard |
| `openwakeword` | `0.6.0` | OK | ONNX wake word |
| `ddgs` | `9.16.1` | OK | DuckDuckGo search |
| `trafilatura` | `2.4.0` | OK | Webpage extraction |
| `playwright` | `1.66.1` | OK | Browser automation |
| `pypdf` | `7.4.2` | OK | PDF reading |
| `python-docx` | `1.2.0` | OK | DOCX reading |
| `openpyxl` | `3.1.5` | OK | XLSX reading |
| `mss` | `10.2.0` | OK | In-memory screen capture |
| `pytesseract` | `0.3.13` | OK | Wrapper only — **native `tesseract` binary missing** |
| `PySide6_Essentials` | `6.12.1` | OK | Native desktop UI |
| `onnxruntime` | `1.32.0` | OK | CPU execution provider |

---

## 4. Local LLM, Voice, Vision & Browser Assets

| Component | Observed Status | Details |
| :--- | :---: | :--- |
| **Ollama Binary** | **PASS** | `J:\Ollama\ollama.EXE` |
| **Ollama Env Vars** | **PASS** | `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1` |
| **Ollama Connectivity (live)** | **PASS** | Reachable on `http://127.0.0.1:11434` (outside sandbox) |
| **`qwen3:1.7b`** | **PASS** | Installed (`1.36 GB`); default primary model |
| **`qwen3:4b`** | **PASS** | Installed (`2.50 GB`); fallback model |
| **Kokoro-ONNX Models** | **PASS (Present)** | `kokoro-v1.0.onnx` (`325.5 MB`), `voices-v1.0.bin` (`28.2 MB`) |
| **openWakeWord ONNX** | **PASS (Present)** | 7 files including `hey_jarvis_v0.1.onnx`, `embedding_model.onnx`, `melspectrogram.onnx`, `silero_vad.onnx` |
| **Silero VAD (Whisper bundle)** | **PASS** | `faster_whisper.vad.get_vad_model()` loads cleanly |
| **Audio Devices** | **PASS (Detected)** | **8** input devices (default index `1`), **14** output devices (default index `4`) |
| **Playwright Chromium** | **PASS (Duplicated)** | `chromium-1228`, `chromium-1260`, `chromium_headless_shell-1228`, `chromium_headless_shell-1260` |
| **Tesseract OCR Binary** | **FAIL (Missing)** | `tesseract` not found on `PATH` |

---

## 5. Workspace Storage Footprint

| Directory | Measured Size | Notes |
| :--- | :---: | :--- |
| `.venv` | **`1012.9 MB`** | Python 3.11 + all 28 packages + `openWakeWord` models |
| `dist` | **`598.1 MB`** | One-folder PyInstaller build (pre-`02_codebase_audit` fixes) |
| `models` | **`337.3 MB`** | Kokoro-ONNX weights |
| `build` | **`94.8 MB`** | PyInstaller intermediate cache (safe to delete after build) |
| `data` | **`0.1 MB`** | Local SQLite DB |
| `logs` | **`0.0 MB`** | `audit.jsonl` |
| **Total** | **`~2.04 GB`** | Excludes Ollama models on `J:\` / user profile |

---

## 6. Offline vs. Internet & Cost / Privilege Compliance

| Requirement | Status | Evidence |
| :--- | :---: | :--- |
| **Zero mandatory paid APIs** | **PASS** | Zero paid SDKs, subscriptions, or API keys required. |
| **Core offline after setup** | **PASS** | Ollama localhost, Whisper (`faster-whisper`), Kokoro/SAPI, `openWakeWord`, SQLite memory, and desktop tools work offline after one-time downloads. |
| **Online-only features** | Expected | `web_search` (`ddgs`), `fetch_webpage`, `browser_navigate`, and one-time model/package downloads require internet. |
| **Hidden CUDA / Docker / WSL** | **PASS (None)** | Not required and not installed (`torch`, `tensorflow`, `jax` absent). |
| **Admin privileges required** | **PASS (None)** | Runs under standard user account; startup uses `HKCU\...\Run`. |

---

## 7. Exact Remediation Commands (Run Only When Approved)

```powershell
# 1. Free disk space on C:\ and I:\ (CRITICAL — currently 0.4 GB free on C:\)
# Delete PyInstaller intermediate build/ cache (~95 MB) after confirming dist/ is not needed mid-build:
Remove-Item -Recurse -Force .\build

# Remove older Playwright Chromium cache (chromium-1228) if unused:
Remove-Item -Recurse -Force "$env:LOCALAPPDATA\ms-playwright\chromium-1228"
Remove-Item -Recurse -Force "$env:LOCALAPPDATA\ms-playwright\chromium_headless_shell-1228"

# 2. Optional: Install Tesseract OCR if you want image-based OCR fallback in inspect_screen:
winget install --id UB-Mannheim.TesseractOCR -e

# 3. Optional: Re-run this repeatable audit script anytime:
.\.venv\Scripts\python.exe scripts\diagnose_environment.py
```

### Live Hardware Status (Not Yet Executed in This Audit)
- Live audio playback (`ravo speak`), live microphone transcription (`ravo mic-check`), live wake word triggering (`ravo wake`), and live PySide6 window rendering (`ravo gui`) are **not** marked passed by this read-only script — run them interactively on your desktop to complete hardware acceptance.
