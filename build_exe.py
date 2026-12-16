"""Build ``SwiftCut.exe`` with PyInstaller.

Two modes, because they suit different situations:

``python build_exe.py``  (default, ``--launcher``)
    Freezes :mod:`launcher` only - a ~10 MB executable that, on first run,
    creates ``.venv``, installs ``requirements.txt`` and offers to fetch
    FFmpeg, then starts the app. **Needs Python 3.10+ on the machine.**
    Best for your own machine and for developers: the app keeps running from
    the source tree, so edits take effect immediately.

``python build_exe.py --bundled``
    Freezes the whole application - Python, PyQt6, OpenCV and Pillow included.
    A ~200 MB folder (or single file with ``--onefile``) that runs on a machine
    with **no Python at all** and installs nothing. Best for releases.

Both write into ``dist/`` and copy the finished executable next to this script.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "swiftcut" / "assets"
ICON = ASSETS / "icon.ico"
DIST = ROOT / "dist"
BUILD = ROOT / "build"
APP_NAME = "SwiftCut"


def ensure_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed. Installing it now...")
        subprocess.run([sys.executable, "-m", "pip", "install", "pyinstaller"],
                       check=True)


def common_flags(name: str, onefile: bool, console: bool) -> list[str]:
    flags = [
        "--noconfirm",
        "--clean",
        f"--name={name}",
        "--onefile" if onefile else "--onedir",
        "--distpath", str(DIST),
        "--workpath", str(BUILD),
        "--specpath", str(BUILD),
    ]
    flags.append("--console" if console else "--windowed")
    if ICON.is_file():
        flags.append(f"--icon={ICON}")
    return flags


def build_launcher(onefile: bool, console: bool) -> Path:
    """Small bootstrapper exe: installs dependencies on first run."""
    cmd = [sys.executable, "-m", "PyInstaller", *common_flags(APP_NAME, onefile, console)]
    # tkinter drives the first-run progress window.
    cmd += ["--hidden-import=tkinter", "--hidden-import=tkinter.ttk",
            "--hidden-import=tkinter.messagebox"]
    # Nothing heavy belongs in a bootstrapper.
    for unwanted in ("PyQt6", "cv2", "numpy", "PIL", "matplotlib"):
        cmd += ["--exclude-module", unwanted]
    cmd.append(str(ROOT / "launcher.py"))
    subprocess.run(cmd, check=True, cwd=ROOT)
    return DIST / (f"{APP_NAME}.exe" if onefile else f"{APP_NAME}/{APP_NAME}.exe")


def locate_ffmpeg_binaries() -> list[Path]:
    """Find ffmpeg/ffprobe on this machine so they can be shipped in the build."""
    sys.path.insert(0, str(ROOT))
    from swiftcut.core.ffmpeg_engine import find_ffmpeg, find_ffprobe

    found = [p for p in (find_ffmpeg(), find_ffprobe()) if p]
    return [Path(p) for p in found]


def build_bundled(onefile: bool, console: bool, with_ffmpeg: bool = False) -> Path:
    """Fully self-contained app: no Python needed on the target machine."""
    separator = ";" if sys.platform == "win32" else ":"
    cmd = [sys.executable, "-m", "PyInstaller", *common_flags(APP_NAME, onefile, console)]
    if ASSETS.is_dir():
        cmd.append(f"--add-data={ASSETS}{separator}swiftcut/assets")

    if with_ffmpeg:
        binaries = locate_ffmpeg_binaries()
        if len(binaries) < 2:
            print("warning: ffmpeg/ffprobe not found - building without them.\n"
                  "         The app will still run, but cannot export until the\n"
                  "         user installs FFmpeg.", file=sys.stderr)
        for binary in binaries:
            # Shipped under ffmpeg/; ffmpeg_engine looks there before PATH.
            cmd.append(f"--add-binary={binary}{separator}ffmpeg")
            print(f"bundling {binary.name} ({binary.stat().st_size / 1048576:.0f} MB)")
    cmd += ["--hidden-import=PyQt6.QtCore", "--hidden-import=PyQt6.QtGui",
            "--hidden-import=PyQt6.QtWidgets",
            "--hidden-import=PyQt6.QtMultimedia",
            "--hidden-import=PyQt6.QtMultimediaWidgets"]
    # Qt ships many modules SwiftCut never touches; dropping them saves ~80 MB.
    for unwanted in ("PyQt6.QtWebEngineCore", "PyQt6.QtWebEngineWidgets",
                     "PyQt6.QtQml", "PyQt6.QtQuick", "PyQt6.Qt3DCore",
                     "PyQt6.QtBluetooth", "tkinter",
                     "matplotlib", "scipy", "pandas"):
        cmd += ["--exclude-module", unwanted]
    cmd.append(str(ROOT / "main.py"))
    subprocess.run(cmd, check=True, cwd=ROOT)
    return DIST / (f"{APP_NAME}.exe" if onefile else f"{APP_NAME}/{APP_NAME}.exe")


def folder_size(path: Path) -> float:
    if path.is_file():
        return path.stat().st_size / 1048576
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1048576


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--launcher", action="store_true",
                      help="small bootstrapper exe (default); needs Python installed")
    mode.add_argument("--bundled", action="store_true",
                      help="self-contained app; no Python needed on the target")
    parser.add_argument("--onefile", action="store_true",
                        help="one .exe instead of a folder (slower to start)")
    parser.add_argument("--console", action="store_true",
                        help="keep a console window open (useful for debugging)")
    parser.add_argument("--with-ffmpeg", action="store_true",
                        help="ship ffmpeg/ffprobe inside a --bundled build, so it "
                             "exports on a machine with nothing installed")
    args = parser.parse_args()

    bundled = args.bundled
    onefile = args.onefile or (not bundled)     # the launcher is always small

    if not ICON.is_file():
        print(f"note: {ICON} is missing, building without an icon")

    ensure_pyinstaller()
    print(f"\nBuilding the {'bundled application' if bundled else 'first-run launcher'}"
          f" ({'onefile' if onefile else 'onedir'})...\n")

    if args.with_ffmpeg and not bundled:
        print("note: --with-ffmpeg only applies to --bundled builds; ignoring it")

    exe = build_bundled(onefile, args.console, args.with_ffmpeg) if bundled \
        else build_launcher(onefile, args.console)

    if not exe.exists():
        print(f"\nBuild finished but {exe} was not found.", file=sys.stderr)
        return 1

    payload = exe if onefile else exe.parent
    print(f"\nBuilt: {exe}")
    print(f"Size : {folder_size(payload):.0f} MB")

    if onefile:
        target = ROOT / exe.name
        shutil.copy2(exe, target)
        print(f"Copied to: {target}")
        print(f"\nDouble-click {target.name} to start {APP_NAME}.")
        if not bundled:
            print("First run creates .venv and installs dependencies; "
                  "later runs start immediately.")
    else:
        print(f"\nDistribute the whole {payload.name} folder; "
              f"{exe.name} inside it is the entry point.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
