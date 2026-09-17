"""Allows ``python -m swiftcut`` to launch the app."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
