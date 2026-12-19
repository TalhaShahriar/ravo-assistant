"""Explicit setup script to download Kokoro-ONNX model assets with user approval."""

from __future__ import annotations

import argparse
from pathlib import Path

import httpx

_RELEASE_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"
_DEFAULT_ASSETS = (
    ("kokoro-v1.0.onnx", f"{_RELEASE_BASE}/kokoro-v1.0.onnx", "310 MB"),
    ("voices-v1.0.bin", f"{_RELEASE_BASE}/voices-v1.0.bin", "27 MB"),
)
_INT8_ASSETS = (
    ("kokoro-v1.0.int8.onnx", f"{_RELEASE_BASE}/kokoro-v1.0.int8.onnx", "109 MB"),
    ("voices-v1.0.bin", f"{_RELEASE_BASE}/voices-v1.0.bin", "27 MB"),
)


def download_file(url: str, dest: Path) -> None:
    """Stream-download a single file to `dest` via a temporary `.part` file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as resp:
        resp.raise_for_status()
        with part.open("wb") as handle:
            for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                handle.write(chunk)
    part.replace(dest)


def main() -> int:
    parser = argparse.ArgumentParser(description="Download Kokoro-ONNX model files for Ravo.")
    parser.add_argument(
        "--dest",
        type=Path,
        default=Path("models/kokoro"),
        help="Target directory (default: models/kokoro)",
    )
    parser.add_argument(
        "--int8",
        action="store_true",
        help="Download smaller INT8 model (kokoro-v1.0.int8.onnx) instead of FP32",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip interactive confirmation prompt",
    )
    args = parser.parse_args()

    assets = _INT8_ASSETS if args.int8 else _DEFAULT_ASSETS
    print("The following Kokoro-ONNX files will be downloaded:")
    for name, url, size in assets:
        print(f"  - {name} (~{size}) <- {url}")
    print(f"Target directory: {args.dest.resolve()}")

    if not args.yes:
        reply = input("Proceed with download? [y/N]: ").strip().lower()
        if reply not in ("y", "yes"):
            print("Download cancelled.")
            return 0

    for name, url, _size in assets:
        target = args.dest / name
        if target.exists():
            print(f"Already exists, skipping: {target}")
            continue
        print(f"Downloading {name}...")
        download_file(url, target)
        print(f"Saved: {target}")

    print("Kokoro-ONNX model setup complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
