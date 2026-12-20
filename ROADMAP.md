# Ravo — Development Roadmap

> One phase at a time. Each phase must pass its acceptance gate before moving on.

| Phase | Deliverable | Status | Acceptance Gate |
| :--- | :--- | :--- | :--- |
| 00 | Environment and model setup | **VERIFIED** | Python 3.11.9, Git, Ollama (`qwen3:4b`, `qwen3:1.7b`), and memory env vars verified |
| 01 | Repository skeleton, docs, CLI health check | **VERIFIED** | `pytest` and `ruff` pass; reproducible setup and CLI health check documented |
| 02 | Local text assistant | **VERIFIED** | Multi-turn chat, bounded context, streaming, cancellation, fallback |
| 03 | Microphone and STT | **VERIFIED** | Push-to-talk transcribes speech; silence and device errors handled |
| 04 | Local TTS | **VERIFIED** | Complete offline voice conversation; stop playback works |
| 05 | Tool registry and permissions | **VERIFIED** | Typed tools return real results; invalid calls rejected |
| 06 | Windows control | **VERIFIED** | Allowlisted app launch, volume, window and media commands verified |
| 07 | Wake word and VAD | **VERIFIED** | Wake phrase, silence detection, follow-up and mute; no self-triggering |
| 08 | Persistent memory | **VERIFIED** | Remember/recall/update/forget survives restart |
| 09 | Web research | **VERIFIED** | Source URLs, bounded retrieval, offline/rate-limit errors handled |
| 10 | Browser automation | **VERIFIED** | Dedicated profile, verified navigation, sensitive action confirmation |
| 11 | File intelligence | **VERIFIED** | Approved-root search and document summaries; traversal blocked |
| 12 | Screen awareness | **VERIFIED** | On-demand UIA/OCR; optional vision benchmark; no retained screenshots |
| 13 | Routines and scheduling | **VERIFIED** | Persistent reminders, missed-job handling, permission enforcement |
| 14 | Personality and project context | **VERIFIED** | Configurable style, preferences and relevant project retrieval |
| 15 | PySide6 desktop interface | **VERIFIED** | Responsive chat, tray, microphone status, confirmation dialogs |
| 16 | Performance optimization | **VERIFIED** | Actual cold/warm benchmarks in `PERFORMANCE.md` |
| 17 | QA and security audit | **VERIFIED** | Regression tests, `SECURITY.md`, `TEST_REPORT.md` |
| 18 | Packaging and startup | **VERIFIED** | One-folder Windows build, opt-in login startup, clean uninstall |

## Milestones
- **v0.1:** Text assistant (Phases 01–02)
- **v0.2:** Voice & wake word (Phases 03–04, 07)
- **v0.3:** Desktop tools & persistent memory (Phases 05–06, 08)
- **v0.4:** Web, files & vision (Phases 09–12)
- **v0.5:** GUI & automation (Phases 13–15)
- **v0.9:** Optimization & security audit (Phases 16–17)
- **v1.0:** Packaged Windows release (Phase 18)
