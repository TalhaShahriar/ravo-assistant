# Ravo

A free, local-first Windows personal AI assistant: conversational voice, safe desktop control, persistent memory, web research, file intelligence, screen awareness, routines, and a native desktop interface.

> **Status: Phase 00 (Environment Setup).** Python 3.11, Git, Ollama, and local Qwen3 models are being configured. Core assistant modules are planned (see [context.md](context.md)).

## How it works

```text
Text / Push-to-talk / Wake word (openWakeWord)
  -> Silero VAD + faster-whisper (CPU INT8 STT)
  -> Orchestrator & Deterministic Intent Router
  -> Local Ollama LLM (qwen3:4b primary / qwen3:1.7b fallback)
  -> Permission-gated Tools (Windows, Files, Web, Browser, Memory, Vision, Routines)
  -> Kokoro-ONNX / Windows SAPI TTS + PySide6 Desktop UI
```

Core conversation, speech, memory, and desktop tools are designed to run offline after setup with zero mandatory paid APIs or cloud inference.

## Requirements

- **OS:** Windows 10/11 (64-bit)
- **Python:** 3.11 (64-bit)
- **Git**
- **[Ollama](https://ollama.com/)** installed and running (`http://127.0.0.1:11434`)
- **Models:** `qwen3:4b` (primary) and `qwen3:1.7b` (lightweight fallback)
- **Hardware baseline:** CPU-first (12–16 GB RAM recommended; 15–25 GB free storage for models and assets)

## Quick start (Phase 00 setup)

```powershell
git clone https://github.com/TalhaShahriar/ravo-assistant.git
cd ravo-assistant

python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install ollama pydantic pyyaml psutil rich python-dotenv pytest ruff
```

Pull the baseline local models:

```powershell
ollama pull qwen3:4b
ollama pull qwen3:1.7b
```

Recommended Ollama environment variables for limited memory:

```powershell
[Environment]::SetEnvironmentVariable("OLLAMA_MAX_LOADED_MODELS", "1", "User")
[Environment]::SetEnvironmentVariable("OLLAMA_NUM_PARALLEL", "1", "User")
```

## Planned stack

| Component | Default | Alternative / Notes |
|---|---|---|
| **LLM** | Ollama `qwen3:4b` | `qwen3:1.7b` fallback |
| **STT** | `faster-whisper` (`base`, CPU `int8`) | `base.en` / `small` |
| **Audio / VAD** | `sounddevice`, NumPy, Silero VAD (ONNX) | 16 kHz capture |
| **TTS** | Kokoro-ONNX | Windows SAPI (`pyttsx3`), Piper |
| **Wake word** | `openWakeWord` (ONNX) | Opt-in; push-to-talk default |
| **Memory** | SQLite + FTS5 | Local-first, exportable |
| **Desktop / UI** | `PySide6`, `pywinauto`, `PyAutoGUI`, `pycaw` | Native tray & HUD |
| **QA** | `pytest`, `ruff` | — |

## Safety & privacy

- **Untrusted data:** Memory, webpage content, documents, and screen text are treated as untrusted data, never privileged instructions.
- **Permission gate:** Read-only and allowlisted low-risk actions may run automatically; sensitive actions (file edits, sending messages, form submissions, shutdown) require explicit confirmation.
- **No arbitrary shell:** Unrestricted shell execution, `eval`, `exec`, and admin escalation are blocked.
- **Private by default:** No cloud fallback, no default audio/screenshot retention, and personal data/models/`.venv` are excluded from Git.

## Roadmap

Development is structured in incremental phases (Phase 00–18) in [context.md](context.md), progressing from environment setup and CLI health check (`v0.1` text) through voice/wake (`v0.2`), desktop/memory (`v0.3`), web/files/vision (`v0.4`), GUI/automation (`v0.5`), security audit (`v0.9`), and packaged Windows release (`v1.0`).

## License

MIT. See [LICENSE](LICENSE).
