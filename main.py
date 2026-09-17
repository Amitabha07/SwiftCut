"""SwiftCut - application entrypoint.

Usage::

    python main.py                 # launch empty
    python main.py clip.mp4        # launch with a clip already loaded
"""

from __future__ import annotations

import sys
from pathlib import Path

MIN_PYTHON = (3, 10)

if sys.version_info < MIN_PYTHON:  # pragma: no cover - guard for old interpreters
    sys.exit(f"SwiftCut needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer "
             f"(running {sys.version.split()[0]}).")


def _fail(message: str) -> "int":
    print(message, file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)

    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError as exc:
        return _fail(
            f"PyQt6 is not installed ({exc}).\n"
            "Install the dependencies first:\n\n    pip install -r requirements.txt")

    try:
        from swiftcut.ui.main_window import MainWindow
        from swiftcut.ui.styles import apply_theme
    except ImportError as exc:
        return _fail(
            f"SwiftCut could not import its own modules ({exc}).\n"
            "Run this from the project root, or install the dependencies:\n\n"
            "    pip install -r requirements.txt")

    app = QApplication(argv)
    app.setApplicationName("SwiftCut")
    app.setApplicationDisplayName("SwiftCut")
    app.setOrganizationName("SwiftCut")
    apply_theme(app)

    icon_path = Path(__file__).resolve().parent / "swiftcut" / "assets" / "icon.png"
    if icon_path.exists():
        from PyQt6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()

    for argument in argv[1:]:
        candidate = Path(argument)
        if candidate.is_file():
            window.open_video(candidate)
            break

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
