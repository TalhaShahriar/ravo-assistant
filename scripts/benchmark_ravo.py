"""Real performance and resource benchmark script for Ravo (CPU-first Windows baseline)."""

from __future__ import annotations

import gc
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np
import psutil

from ravo.brain.ollama_client import OllamaProvider
from ravo.core.config import LLMConfig, RavoConfig
from ravo.core.interfaces import ChatMessage
from ravo.core.router import IntentRouter
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import ToolRegistry
from ravo.tools.system import register_system_tools


def _ollama_mem_mb() -> float:
    total = 0.0
    for proc in psutil.process_iter(["name", "memory_info"]):
        try:
            name = (proc.info["name"] or "").lower()
            is_ollama = "ollama" in name or "llama-server" in name
            if is_ollama and proc.info["memory_info"] is not None:
                total += proc.info["memory_info"].rss / (1024 * 1024)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return round(total, 1)


def _measure_cli_startup() -> tuple[float, float]:
    cmd = [sys.executable, "-m", "ravo", "--version"]
    t0 = time.perf_counter()
    subprocess.run(cmd, cwd=str(ROOT), capture_output=True, shell=False, check=False)
    cold = time.perf_counter() - t0

    t1 = time.perf_counter()
    subprocess.run(cmd, cwd=str(ROOT), capture_output=True, shell=False, check=False)
    warm = time.perf_counter() - t1
    return round(cold, 3), round(warm, 3)


def _measure_router_20() -> tuple[float, float, float, float]:
    reg = ToolRegistry()
    register_system_tools(reg)
    executor = ToolExecutor(reg)
    router = IntentRouter(executor)
    proc = psutil.Process()
    rss_start = proc.memory_info().rss / (1024 * 1024)
    times: list[float] = []
    prompts = ["what time is it", "what is the date", "memory usage", "system info"]
    try:
        for i in range(20):
            t0 = time.perf_counter()
            router.try_handle(prompts[i % len(prompts)])
            times.append((time.perf_counter() - t0) * 1000.0)
    finally:
        executor.close()
    rss_end = proc.memory_info().rss / (1024 * 1024)
    return (
        round(min(times), 2),
        round(sum(times) / len(times), 2),
        round(max(times), 2),
        round(rss_end - rss_start, 2),
    )


def _measure_llm(model: str) -> dict[str, object]:
    cfg = LLMConfig(model=model, fallback_model="", num_predict=64, think=False)
    provider = OllamaProvider(cfg)
    msgs = [ChatMessage(role="user", content="Say hello in one short sentence.")]
    t0 = time.perf_counter()
    ttft: float | None = None
    chunks = 0
    final_metrics = None
    for chunk in provider.stream_chat(msgs):
        if chunk.text and ttft is None:
            ttft = time.perf_counter() - t0
        if chunk.text:
            chunks += 1
        if chunk.done:
            final_metrics = chunk.metrics
    total = time.perf_counter() - t0
    return {
        "model": model,
        "ttft_s": round(ttft, 3) if ttft is not None else None,
        "total_s": round(total, 3),
        "eval_tokens": final_metrics.eval_count if final_metrics else 0,
        "tok_per_s": final_metrics.tokens_per_second if final_metrics else 0.0,
        "ollama_rss_mb": _ollama_mem_mb(),
    }


def _measure_kokoro() -> dict[str, object]:
    model_path = ROOT / "models" / "kokoro" / "kokoro-v1.0.onnx"
    voices_path = ROOT / "models" / "kokoro" / "voices-v1.0.bin"
    if not model_path.exists() or not voices_path.exists():
        return {"available": False}
    from kokoro_onnx import Kokoro

    t0 = time.perf_counter()
    kokoro = Kokoro(str(model_path), str(voices_path))
    load_s = time.perf_counter() - t0

    t1 = time.perf_counter()
    samples, sr = kokoro.create("Systems are ready.", voice="bm_george", speed=1.0, lang="en-gb")
    synth_s = time.perf_counter() - t1
    audio_s = len(samples) / float(sr) if sr > 0 else 0.0
    return {
        "available": True,
        "load_s": round(load_s, 3),
        "synth_s": round(synth_s, 3),
        "audio_s": round(audio_s, 3),
        "rtf": round(synth_s / audio_s, 2) if audio_s > 0 else None,
    }


def main() -> int:
    proc = psutil.Process()
    vm = psutil.virtual_memory()
    print("=== System Snapshot ===")
    tot_gb = vm.total / (1024**3)
    avail_gb = vm.available / (1024**3)
    print(f"RAM usable: {tot_gb:.2f} GB | available: {avail_gb:.2f} GB")
    rss_start = proc.memory_info().rss / (1024**2)
    print(f"Idle Python RSS: {rss_start:.1f} MB | threads: {threading.active_count()}")
    print(f"Ollama RSS (before): {_ollama_mem_mb():.1f} MB")

    print("\n=== CLI Startup (python -m ravo --version) ===")
    cold_s, warm_s = _measure_cli_startup()
    print(f"Cold: {cold_s}s | Warm: {warm_s}s")

    print("\n=== 20 Consecutive Deterministic Router Turns ===")
    r_min, r_avg, r_max, r_delta = _measure_router_20()
    print(f"min={r_min}ms avg={r_avg}ms max={r_max}ms | RSS delta={r_delta} MB")

    print("\n=== LLM Comparison (qwen3:1.7b vs qwen3:4b) ===")
    for model in ("qwen3:1.7b", "qwen3:4b"):
        try:
            print(_measure_llm(model))
        except Exception as exc:
            print(f"{model}: FAILED ({exc})")

    print("\n=== Kokoro-ONNX TTS Synthesis ===")
    print(_measure_kokoro())

    gc.collect()
    print("\n=== End Snapshot ===")
    rss_end = proc.memory_info().rss / (1024**2)
    print(f"Final Python RSS: {rss_end:.1f} MB | threads: {threading.active_count()}")
    print(f"Ollama RSS (after): {_ollama_mem_mb():.1f} MB")
    _ = np.zeros(1, dtype=np.float32)  # keep numpy loaded reference consistent
    _ = RavoConfig()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
