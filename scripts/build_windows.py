"""One-folder Windows packaging helper for Ravo (keeps models and data external)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def main() -> int:
    pyinstaller = shutil.which("pyinstaller")
    if pyinstaller is None:
        print(
            "PyInstaller is not installed in the active environment.\n"
            "Install it with:\n"
            "  pip install pyinstaller\n"
            "Then re-run:\n"
            "  python scripts/build_windows.py"
        )
        return 1

    root = Path(__file__).resolve().parent.parent
    cmd = [
        pyinstaller,
        "--noconfirm",
        "--onedir",
        "--name",
        "Ravo",
        "--paths",
        str(root),
        str(root / "ravo" / "__main__.py"),
    ]
    print("Building one-folder Windows distribution (models/ and data/ stay external)...")
    result = subprocess.run(cmd, cwd=str(root), shell=False, check=False)
    if result.returncode == 0:
        print(f"Build complete: {root / 'dist' / 'Ravo' / 'Ravo.exe'}")
    return int(result.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
