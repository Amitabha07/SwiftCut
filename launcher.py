"""First-run bootstrapper for SwiftCut.

Double-clicked (as ``SwiftCut.exe`` or ``SwiftCut.bat``) this will, on the very
first run:

1. find a system Python 3.10+,
2. create a private ``.venv`` next to the app,
3. ``pip install -r requirements.txt`` into it,
4. offer to download FFmpeg if it is not already installed,
5. start the app.

Every later run skips straight to step 5, so it costs a fraction of a second.
Dependencies are re-installed automatically whenever ``requirements.txt``
changes (its hash is recorded in the venv).

This module deliberately imports **only the standard library** - it has to run
before anything is installed.
"""

from __future__ import annotations

import hashlib
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, List, Optional

APP_NAME = "SwiftCut"
MIN_PYTHON = (3, 10)
REQUIRED_MODULES = ["PyQt6.QtWidgets", "cv2", "PIL", "numpy"]

FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
FFMPEG_HOME = Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\ffmpeg"))

IS_WINDOWS = sys.platform == "win32"


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #


def app_root() -> Path:
    """Directory holding ``main.py`` and ``requirements.txt``.

    Works both as a plain script and as a PyInstaller-frozen launcher, where
    ``__file__`` points into a temporary extraction directory.
    """
    candidates: List[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates += [exe_dir, exe_dir.parent]
    else:
        candidates.append(Path(__file__).resolve().parent)
    candidates.append(Path.cwd())

    for folder in candidates:
        if (folder / "main.py").is_file() and (folder / "requirements.txt").is_file():
            return folder
    return candidates[0]


ROOT = app_root()
VENV_DIR = ROOT / ".venv"
REQUIREMENTS = ROOT / "requirements.txt"
STAMP = VENV_DIR / ".swiftcut-ready"


def venv_python(windowed: bool = False) -> Path:
    """Path to the interpreter inside the private venv."""
    if IS_WINDOWS:
        name = "pythonw.exe" if windowed else "python.exe"
        return VENV_DIR / "Scripts" / name
    return VENV_DIR / "bin" / "python"


def _no_window() -> dict:
    if IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def requirements_hash() -> str:
    try:
        return hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()[:16]
    except OSError:
        return "none"


# --------------------------------------------------------------------------- #
# Progress reporting - a small Tk window, or the console if Tk is unavailable
# --------------------------------------------------------------------------- #


class ConsoleUI:
    """Fallback reporter used when tkinter is missing or --console is passed."""

    def __init__(self) -> None:
        self.cancelled = False

    def status(self, text: str) -> None:
        print(f"[{APP_NAME}] {text}", flush=True)

    def detail(self, text: str) -> None:
        print(f"    {text}", flush=True)

    def progress(self, fraction: Optional[float]) -> None:
        pass

    def ask(self, title: str, message: str) -> bool:
        try:
            return input(f"{message} [y/N] ").strip().lower().startswith("y")
        except EOFError:
            return False

    def fail(self, title: str, message: str) -> None:
        print(f"\n!! {title}\n{message}", file=sys.stderr, flush=True)

    def run(self, worker: Callable[["ConsoleUI"], None]) -> None:
        worker(self)

    def done(self) -> None:
        pass


class TkUI:
    """A minimal dark progress window shown while bootstrapping."""

    def __init__(self) -> None:
        import tkinter as tk
        from tkinter import ttk

        self._tk = tk
        self._queue: "queue.Queue[tuple]" = queue.Queue()
        self.cancelled = False

        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.configure(bg="#121419")
        self.root.resizable(False, False)
        width, height = 460, 190
        x = (self.root.winfo_screenwidth() - width) // 2
        y = (self.root.winfo_screenheight() - height) // 2
        self.root.geometry(f"{width}x{height}+{x}+{y}")

        icon = ROOT / "swiftcut" / "assets" / "icon.ico"
        if icon.is_file():
            try:
                self.root.iconbitmap(str(icon))
            except Exception:
                pass

        tk.Label(self.root, text=APP_NAME, bg="#121419", fg="#e7eaf0",
                 font=("Segoe UI", 16, "bold")).pack(pady=(22, 2))
        tk.Label(self.root, text="Preparing on first run - this happens once.",
                 bg="#121419", fg="#6b7486", font=("Segoe UI", 9)).pack()

        self._status = tk.Label(self.root, text="Starting...", bg="#121419",
                                fg="#98a1b3", font=("Segoe UI", 10))
        self._status.pack(pady=(16, 6))

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("SC.Horizontal.TProgressbar", troughcolor="#20242d",
                        background="#4da3ff", bordercolor="#20242d",
                        lightcolor="#4da3ff", darkcolor="#4da3ff")
        self._bar = ttk.Progressbar(self.root, style="SC.Horizontal.TProgressbar",
                                    mode="indeterminate", length=380)
        self._bar.pack()
        self._bar.start(12)

        self._detail = tk.Label(self.root, text="", bg="#121419", fg="#6b7486",
                                font=("Consolas", 8))
        self._detail.pack(pady=(8, 0))

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- thread-safe reporting ------------------------------------------- #

    def status(self, text: str) -> None:
        self._queue.put(("status", text))

    def detail(self, text: str) -> None:
        self._queue.put(("detail", text[:78]))

    def progress(self, fraction: Optional[float]) -> None:
        self._queue.put(("progress", fraction))

    def ask(self, title: str, message: str) -> bool:
        answer: "queue.Queue[bool]" = queue.Queue()
        self._queue.put(("ask", (title, message, answer)))
        return answer.get()

    def fail(self, title: str, message: str) -> None:
        answer: "queue.Queue[bool]" = queue.Queue()
        self._queue.put(("fail", (title, message, answer)))
        answer.get()

    def done(self) -> None:
        self._queue.put(("quit", None))

    def _on_close(self) -> None:
        self.cancelled = True

    # -- main loop --------------------------------------------------------- #

    def run(self, worker: Callable[["TkUI"], None]) -> None:
        def body() -> None:
            try:
                worker(self)
            finally:
                self.done()

        threading.Thread(target=body, daemon=True).start()
        self.root.after(60, self._pump)
        self.root.mainloop()

    def _pump(self) -> None:
        from tkinter import messagebox

        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "status":
                    self._status.config(text=payload)
                elif kind == "detail":
                    self._detail.config(text=payload)
                elif kind == "progress":
                    if payload is None:
                        self._bar.config(mode="indeterminate")
                        self._bar.start(12)
                    else:
                        self._bar.stop()
                        self._bar.config(mode="determinate", maximum=100,
                                         value=max(0, min(100, payload * 100)))
                elif kind == "ask":
                    title, message, answer = payload
                    answer.put(bool(messagebox.askyesno(title, message)))
                elif kind == "fail":
                    title, message, answer = payload
                    messagebox.showerror(title, message)
                    answer.put(True)
                elif kind == "quit":
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(60, self._pump)


class QuietUI:
    """Shows nothing at all - used on warm starts, where there is no work to report.

    Only failures surface, as a message box, so a launch that goes wrong is
    never silent.
    """

    def __init__(self) -> None:
        self.cancelled = False

    def status(self, text: str) -> None:
        pass

    def detail(self, text: str) -> None:
        pass

    def progress(self, fraction: Optional[float]) -> None:
        pass

    def ask(self, title: str, message: str) -> bool:
        return False

    def fail(self, title: str, message: str) -> None:
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(title, message)
            root.destroy()
        except Exception:
            print(f"{title}\n{message}", file=sys.stderr, flush=True)

    def run(self, worker: Callable[["QuietUI"], None]) -> None:
        worker(self)

    def done(self) -> None:
        pass


def make_ui(force_console: bool = False):
    if force_console:
        return ConsoleUI()
    # Warm start: everything is already installed, so show no window at all -
    # the app's own window is the only thing that should appear.
    if dependencies_satisfied():
        return QuietUI()
    try:
        import tkinter  # noqa: F401
        return TkUI()
    except Exception:
        return ConsoleUI()


# --------------------------------------------------------------------------- #
# Bootstrap steps
# --------------------------------------------------------------------------- #


class BootstrapError(RuntimeError):
    """Raised with a user-facing message when a step cannot continue."""


def find_system_python() -> str:
    """Locate a Python 3.10+ interpreter to build the venv with."""
    if not getattr(sys, "frozen", False) and sys.version_info >= MIN_PYTHON:
        return sys.executable

    probes: List[List[str]] = []
    if IS_WINDOWS:
        probes.append(["py", "-3", "-c", "import sys; print(sys.executable)"])
    for name in ("python3", "python"):
        found = shutil.which(name)
        if found:
            probes.append([found, "-c", "import sys; print(sys.executable)"])

    for probe in probes:
        try:
            out = subprocess.run(probe, capture_output=True, text=True, timeout=25,
                                 **_no_window())
        except Exception:
            continue
        path = out.stdout.strip().splitlines()[-1] if out.stdout.strip() else ""
        if out.returncode != 0 or not path or not Path(path).exists():
            continue
        if _python_version_ok(path):
            return path

    raise BootstrapError(
        f"{APP_NAME} needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer, and none "
        "was found on this computer.\n\n"
        "Install it from https://www.python.org/downloads/ and tick "
        '"Add python.exe to PATH" during setup, then start ' f"{APP_NAME} again.")


def _python_version_ok(executable: str) -> bool:
    try:
        out = subprocess.run(
            [executable, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
            capture_output=True, text=True, timeout=25, **_no_window())
        major, minor = (int(p) for p in out.stdout.strip().split("."))
        return (major, minor) >= MIN_PYTHON
    except Exception:
        return False


def ensure_venv(ui, python_exe: str) -> None:
    if venv_python().exists():
        return
    ui.status("Creating a private environment...")
    ui.detail(str(VENV_DIR))
    result = subprocess.run([python_exe, "-m", "venv", str(VENV_DIR)],
                            capture_output=True, text=True, **_no_window())
    if result.returncode != 0 or not venv_python().exists():
        raise BootstrapError("Could not create the virtual environment.\n\n"
                             + (result.stderr or result.stdout or "")[-800:])


_deps_ok: Optional[bool] = None


def dependencies_satisfied(recheck: bool = False) -> bool:
    """True when the venv has every required module and matches requirements.txt.

    The answer is cached: it costs a subprocess launch and is asked twice on a
    warm start (once to decide whether to show a window, once to bootstrap).
    """
    global _deps_ok
    if _deps_ok is not None and not recheck:
        return _deps_ok
    _deps_ok = _check_dependencies()
    return _deps_ok


def _check_dependencies() -> bool:
    if not venv_python().exists():
        return False
    try:
        if STAMP.read_text(encoding="utf-8").strip() != requirements_hash():
            return False
    except OSError:
        return False
    check = "import " + ", ".join(REQUIRED_MODULES)
    try:
        return subprocess.run([str(venv_python()), "-c", check],
                              capture_output=True, timeout=120,
                              **_no_window()).returncode == 0
    except Exception:
        return False


def install_dependencies(ui) -> None:
    ui.status("Installing dependencies (a few minutes, once)...")
    ui.progress(None)

    commands = [
        [str(venv_python()), "-m", "pip", "install", "--upgrade", "pip"],
        [str(venv_python()), "-m", "pip", "install", "-r", str(REQUIREMENTS)],
    ]
    for command in commands:
        process = subprocess.Popen(command, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True,
                                   encoding="utf-8", errors="replace",
                                   bufsize=1, **_no_window())
        tail: List[str] = []
        assert process.stdout is not None
        for line in process.stdout:
            line = line.strip()
            if not line:
                continue
            tail.append(line)
            del tail[:-40]
            if line.startswith(("Collecting", "Downloading", "Installing",
                                "Requirement already", "Successfully")):
                ui.detail(line)
            if ui.cancelled:
                process.terminate()
                raise BootstrapError("Cancelled.")
        if process.wait() != 0:
            raise BootstrapError("Installing dependencies failed.\n\n"
                                 + "\n".join(tail[-12:]))

    STAMP.write_text(requirements_hash(), encoding="utf-8")
    global _deps_ok
    _deps_ok = True
    ui.detail("dependencies ready")


# --------------------------------------------------------------------------- #
# FFmpeg (optional - the app runs without it, minus exporting)
# --------------------------------------------------------------------------- #


def find_ffmpeg() -> Optional[str]:
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidates = [FFMPEG_HOME / "bin" / "ffmpeg.exe",
                  Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
                  Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe"))]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def ensure_ffmpeg(ui) -> None:
    """Offer a no-admin FFmpeg install when none is present (Windows only)."""
    if find_ffmpeg():
        return
    if not IS_WINDOWS:
        ui.detail("ffmpeg not found - install it with your package manager")
        return
    wanted = ui.ask(
        f"{APP_NAME}: install FFmpeg?",
        "FFmpeg was not found. It is required to export video (about 100 MB, "
        "installed to your user profile - no administrator rights needed).\n\n"
        "Preview, frame stepping and snapshots work without it.\n\n"
        "Download and install FFmpeg now?")
    if not wanted:
        return

    import tempfile
    import urllib.request
    import zipfile

    ui.status("Downloading FFmpeg...")
    tmp = Path(tempfile.mkdtemp(prefix="swiftcut_ffmpeg_"))
    archive = tmp / "ffmpeg.zip"
    try:
        def report(blocks: int, block_size: int, total: int) -> None:
            if total > 0:
                ui.progress(min(1.0, blocks * block_size / total))
                ui.detail(f"{blocks * block_size / 1048576:.0f} MB of "
                          f"{total / 1048576:.0f} MB")

        urllib.request.urlretrieve(FFMPEG_URL, archive, reporthook=report)

        ui.status("Installing FFmpeg...")
        ui.progress(None)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(tmp)
        inner = next((p for p in tmp.iterdir() if p.is_dir()), None)
        if inner is None:
            raise BootstrapError("The FFmpeg archive looked empty.")

        FFMPEG_HOME.mkdir(parents=True, exist_ok=True)
        for item in inner.iterdir():
            target = FFMPEG_HOME / item.name
            if target.exists():
                shutil.rmtree(target, ignore_errors=True) if target.is_dir() else target.unlink()
            shutil.move(str(item), str(target))

        _append_user_path(str(FFMPEG_HOME / "bin"))
        ui.detail(f"installed to {FFMPEG_HOME}")
    except BootstrapError:
        raise
    except Exception as exc:
        # Not fatal: SwiftCut still runs, it just cannot export yet.
        ui.detail(f"FFmpeg install skipped ({type(exc).__name__})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _append_user_path(folder: str) -> None:
    """Append *folder* to the persistent user PATH (no admin required)."""
    if not IS_WINDOWS:
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                            winreg.KEY_READ | winreg.KEY_WRITE) as key:
            try:
                current, kind = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                current, kind = "", winreg.REG_EXPAND_SZ
            parts = [p for p in str(current).split(";") if p]
            if folder in parts:
                return
            winreg.SetValueEx(key, "Path", 0, kind, ";".join(parts + [folder]))
    except Exception:
        pass
    os.environ["PATH"] = os.environ.get("PATH", "") + ";" + folder


# --------------------------------------------------------------------------- #
# Launch
# --------------------------------------------------------------------------- #


def launch_app(ui) -> None:
    """Start main.py with the venv interpreter and hand over."""
    ui.status(f"Starting {APP_NAME}...")
    ui.progress(None)

    interpreter = venv_python(windowed=IS_WINDOWS)
    if not interpreter.exists():
        interpreter = venv_python()

    process = subprocess.Popen([str(interpreter), str(ROOT / "main.py"), *sys.argv[1:]],
                               cwd=str(ROOT), stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace", **_no_window())

    # Give it a moment: if it dies immediately, surface why instead of the
    # app silently "not opening".
    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output = (process.stdout.read() if process.stdout else "") or ""
            if process.returncode != 0:
                raise BootstrapError(
                    f"{APP_NAME} closed straight after starting "
                    f"(exit code {process.returncode}).\n\n{output.strip()[-900:]}")
            return
        time.sleep(0.2)


def bootstrap(ui) -> None:
    try:
        if not REQUIREMENTS.is_file() or not (ROOT / "main.py").is_file():
            raise BootstrapError(
                f"Could not find main.py and requirements.txt.\n\nLooked in: {ROOT}\n\n"
                "Keep the launcher in the same folder as the app.")

        if dependencies_satisfied():
            launch_app(ui)
            return

        ui.status("Looking for Python...")
        python_exe = find_system_python()
        ui.detail(python_exe)

        ensure_venv(ui, python_exe)
        install_dependencies(ui)
        ensure_ffmpeg(ui)
        launch_app(ui)
    except BootstrapError as exc:
        ui.fail(f"{APP_NAME} could not start", str(exc))
    except Exception as exc:  # pragma: no cover - last-resort safety net
        ui.fail(f"{APP_NAME} could not start", f"{type(exc).__name__}: {exc}")


def main() -> int:
    if "--console" in sys.argv:
        sys.argv.remove("--console")
        ui = make_ui(force_console=True)
    else:
        ui = make_ui()

    if "--check" in sys.argv:          # used by the test suite
        print("root:", ROOT)
        print("venv:", VENV_DIR, "exists" if venv_python().exists() else "missing")
        print("deps satisfied:", dependencies_satisfied())
        print("ffmpeg:", find_ffmpeg() or "not found")
        return 0

    ui.run(bootstrap)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
