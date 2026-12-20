# Ravo — Performance Benchmarks (`PERFORMANCE.md`)

Measured on AMD Ryzen 5 5600G (6 cores / 12 threads), 16 GB physical RAM (~11.8 GB usable), CPU-only inference (Windows, Python 3.11.9, Ollama `0.40.24`).

## Measured LLM Benchmarks

| Model | Mode | Load | Eval Tokens | Total Duration | Throughput |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `qwen3:4b` (2.5 GB) | `ollama run --verbose` (thinking on) | 4.31 s | 559 | 45.22 s | 13.79 tok/s |
| `qwen3:4b` (2.5 GB) | API `think=false`, `num_predict=256` | — | 256 | 23.14 s | 13.94 tok/s |
| `qwen3:4b` (2.5 GB) | API `think=false`, `num_predict=512` | — | 314 | 21.42 s | 14.73 tok/s |
| `qwen3:1.7b` (1.4 GB) | `ollama run --verbose` (thinking on) | 2.45 s | 187 | 8.71 s | 30.76 tok/s |
| `qwen3:1.7b` (1.4 GB) | API `think=false` (greeting) | — | 13 | ~1–3 s | ~30 tok/s |

### Key Optimizations Applied
- **Default primary model set to `qwen3:1.7b`** (with `qwen3:4b` as fallback/optional via `/model qwen3:4b`): `qwen3:1.7b` respects `think=false` cleanly on Ollama `0.40.24` and is ~5× faster end-to-end than `qwen3:4b`.
- **Single-model memory caps:** `OLLAMA_MAX_LOADED_MODELS=1` and `OLLAMA_NUM_PARALLEL=1` set in User environment.
- **Deterministic routing bypass:** Time, date, RAM, memory, CPU, disk, battery, app launch, volume, mute, media, and web search bypass the LLM completely (`<5 ms` for most tools, `~200 ms` for `psutil.cpu_percent(interval=0.2)`).
- **Sequential heavy inference:** TTS playback runs sequentially after LLM generation finishes; vision unloads the text model (`keep_alive=0`) before loading an optional vision model.
- **Lightweight ONNX / SQLite:** Reused `faster-whisper`'s bundled Silero VAD ONNX (`32 ms` chunks, no PyTorch), lazy-imported `openWakeWord`, and used built-in SQLite + FTS5 (`<2 ms` local recall).
- **Test suite:** 69 unit tests run in `3.54 s` (1 optional live Ollama test skipped offline).
