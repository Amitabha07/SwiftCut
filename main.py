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


def write_diagnostics(target: Path) -> int:
    """Dump environment details to *target* and exit.

    A packaged build has no console, so ``SwiftCut.exe --diagnostics`` writing a
    file is the only way to see what it actually detected. Handy in bug reports.
    """
    from swiftcut.core.ffmpeg_engine import (ffmpeg_version, find_ffmpeg,
                                             find_ffprobe, pick_video_encoder)

    ffmpeg = find_ffmpeg()
    lines = [
        "SwiftCut diagnostics",
        "=" * 52,
        f"python       : {sys.version.split()[0]}",
        f"frozen       : {bool(getattr(sys, 'frozen', False))}",
        f"executable   : {sys.executable}",
        f"ffmpeg       : {ffmpeg or 'NOT FOUND'}",
        f"ffprobe      : {find_ffprobe() or 'NOT FOUND'}",
        f"ffmpeg build : {ffmpeg_version(ffmpeg) if ffmpeg else 'n/a'}",
        f"encoder      : {pick_video_encoder(ffmpeg) if ffmpeg else 'n/a'}",
    ]
    try:
        import cv2
        lines.append(f"opencv       : {cv2.__version__}")
    except Exception as exc:
        lines.append(f"opencv       : FAILED ({exc})")
    try:
        from PyQt6.QtCore import QT_VERSION_STR
        lines.append(f"qt           : {QT_VERSION_STR}")
    except Exception as exc:
        lines.append(f"qt           : FAILED ({exc})")

    report = "\n".join(lines) + "\n"
    target.write_text(report, encoding="utf-8")
    print(report)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)

    if "--diagnostics" in argv:
        index = argv.index("--diagnostics")
        explicit = argv[index + 1] if len(argv) > index + 1 else None
        default = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) \
            else Path.cwd()
        return write_diagnostics(Path(explicit) if explicit else default / "swiftcut-diagnostics.txt")

    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError as exc:
        return _fail(
            f"PyQt6 is not installed ({exc}).\n"
            "Install the dependencies first:\n\n    pip install -r requirements.txt")

    try:
        from swiftcut.ui.i18n import init_language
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
    # Remembered choice, else the system locale, else English. Must happen
    # before MainWindow is built so the first paint is already translated.
    init_language()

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
