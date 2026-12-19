"""Module entry point for `python -m ravo`."""

from __future__ import annotations

import sys

from ravo.cli import main

if __name__ == "__main__":
    sys.exit(main())
