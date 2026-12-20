"""Read-only environment, dependency, and hardware diagnostic script for Ravo."""

from __future__ import annotations

import importlib
import importlib.metadata as md
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent.parent

CHECK_IMPORTS = [
    ("ollama", "ollama"),
    ("pydantic", "pydantic"),
    ("PyYAML", "yaml"),
    ("psutil", "psutil"),
    ("rich", "rich"),
    ("python-dotenv", "dotenv"),
    ("faster-whisper", "faster_whisper"),
    ("sounddevice", "sounddevice"),
    ("numpy", "numpy"),
    ("soundfile", "soundfile"),
    ("kokoro-onnx", "kokoro_onnx"),
    ("pyttsx3", "pyttsx3"),
    ("PyAutoGUI", "pyautogui"),
    ("pywinauto", "pywinauto"),
    ("pycaw", "pycaw"),
    ("comtypes", "comtypes"),
    ("pyperclip", "pyperclip"),
    ("openwakeword", "openwakeword"),
    ("ddgs", "ddgs"),
    ("trafilatura", "trafilatura"),
    ("playwright", "playwright"),
    ("pypdf", "pypdf"),
    ("python-docx", "docx"),
    ("openpyxl", "openpyxl"),
    ("mss", "mss"),
    ("pytesseract", "pytesseract"),
    ("PySide6_Essentials", "PySide6.QtWidgets"),
    ("onnxruntime", "onnxruntime"),
]


def _dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                continue
    return round(total / (1024 * 1024), 1)


def _section(title: str) -> None:
    print(f"\n=== {title} ===")


def main() -> int:
    _section("System & Hardware")
    vm = psutil.virtual_memory()
    print(f"OS: {platform.platform()}")
    print(f"Processor: {platform.processor()}")
    phys = psutil.cpu_count(logical=False)
    logi = psutil.cpu_count(logical=True)
    print(f"CPU Cores: {phys} physical / {logi} logical")
    tot_gb = vm.total / (1024**3)
    avail_gb = vm.available / (1024**3)
    print(f"RAM: {tot_gb:.2f} GB usable / {avail_gb:.2f} GB available ({vm.percent}% used)")
    for drive in ("C:\\", str(ROOT.anchor)):
        try:
            du = psutil.disk_usage(drive)
            free_d = du.free / (1024**3)
            tot_d = du.total / (1024**3)
            print(f"Disk {drive}: {free_d:.1f} GB free / {tot_d:.1f} GB total")
        except OSError:
            pass
    print(f"Python: {sys.version} ({sys.executable})")
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    print(f"In venv: {in_venv} (prefix={sys.prefix})")

    _section("Declared Dependencies & Imports")
    for pkg, mod in CHECK_IMPORTS:
        try:
            ver = md.version(pkg)
        except md.PackageNotFoundError:
            ver = "NOT INSTALLED"
        try:
            importlib.import_module(mod)
            imp_ok = "OK"
        except Exception as exc:
            imp_ok = f"FAIL ({exc})"
        print(f"  {pkg:<20} ver={ver:<14} import={imp_ok}")

    _section("pip check")
    pip_check = subprocess.run(
        [sys.executable, "-m", "pip", "check"],
        capture_output=True,
        text=True,
        shell=False,
        check=False,
    )
    print((pip_check.stdout or pip_check.stderr).strip())

    _section("ONNX / CUDA / Optional Heavyweight Check")
    try:
        import onnxruntime as ort

        print(f"onnxruntime providers: {ort.get_available_providers()}")
    except Exception as exc:
        print(f"onnxruntime check failed: {exc}")
    for heavy in ("torch", "tensorflow", "jax"):
        try:
            md.version(heavy)
            print(f"WARNING: {heavy} is installed")
        except md.PackageNotFoundError:
            print(f"{heavy}: not installed (good for CPU-first footprint)")

    _section("Ollama & Environment Variables")
    ollama_bin = shutil.which("ollama")
    print(f"ollama binary: {ollama_bin or 'NOT FOUND ON PATH'}")
    print(f"OLLAMA_MAX_LOADED_MODELS={os.environ.get('OLLAMA_MAX_LOADED_MODELS', '(unset)')}")
    print(f"OLLAMA_NUM_PARALLEL={os.environ.get('OLLAMA_NUM_PARALLEL', '(unset)')}")
    try:
        import ollama

        client = ollama.Client(host="http://127.0.0.1:11434", timeout=3.0)
        resp = client.list()
        models = getattr(resp, "models", None) or []
        names = [getattr(m, "model", None) or str(m) for m in models]
        print(f"Ollama localhost reachable: YES; models={names}")
    except Exception as exc:
        print(f"Ollama localhost reachable: NO ({exc})")

    _section("Local Models & External Binaries")
    kokoro_dir = ROOT / "models" / "kokoro"
    for fname in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
        f = kokoro_dir / fname
        if f.exists():
            mb = round(f.stat().st_size / 1e6, 1)
            print(f"  Kokoro {fname}: EXISTS ({mb} MB)")
        else:
            print(f"  Kokoro {fname}: MISSING")

    try:
        import openwakeword

        oww_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
        if oww_dir.exists():
            files = sorted(p.name for p in oww_dir.iterdir() if p.is_file())
            print(f"  openWakeWord models ({len(files)}): {files}")
        else:
            print(f"  openWakeWord models dir MISSING: {oww_dir}")
    except Exception as exc:
        print(f"  openWakeWord check failed: {exc}")

    try:
        from faster_whisper.vad import get_vad_model

        get_vad_model()
        print("  Silero VAD (bundled faster-whisper ONNX): OK")
    except Exception as exc:
        print(f"  Silero VAD check failed: {exc}")

    tesseract_bin = shutil.which("tesseract")
    print(f"  Tesseract OCR binary on PATH: {tesseract_bin or 'NOT FOUND'}")

    pw_cache = Path.home() / "AppData" / "Local" / "ms-playwright"
    if pw_cache.exists():
        chromes = sorted(
            p.name
            for p in pw_cache.iterdir()
            if p.is_dir() and "chromium" in p.name.lower()
        )
        print(f"  Playwright Chromium cache: {chromes or 'NONE'}")
    else:
        print("  Playwright Chromium cache: MISSING")

    _section("Audio Devices (sounddevice)")
    try:
        import sounddevice as sd

        devs = sd.query_devices()
        default_in, default_out = sd.default.device
        inputs = [d for d in devs if d.get("max_input_channels", 0) > 0]
        outputs = [d for d in devs if d.get("max_output_channels", 0) > 0]
        print(f"  Input devices: {len(inputs)} (default index={default_in})")
        print(f"  Output devices: {len(outputs)} (default index={default_out})")
    except Exception as exc:
        print(f"  Audio query failed: {exc}")

    _section("Workspace Disk Usage (MB)")
    for sub in (".venv", "models", "data", "dist", "build", "logs"):
        print(f"  {sub:<8}: {_dir_size_mb(ROOT / sub):.1f} MB")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
