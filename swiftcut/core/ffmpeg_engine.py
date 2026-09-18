"""FFmpeg integration: binary discovery, probing, command building and workers.

Design rules for this module:

* It never touches Qt widgets and knows nothing about the UI layout.
* Every FFmpeg invocation is built by a small pure function (``build_*``) that
  returns an :class:`EncodeTask`.  That makes the command line inspectable and
  unit-testable without ever launching a process.
* Nothing decodes or re-encodes pixels in a Python loop.  Python only ever
  supervises an FFmpeg child process (video) or hands a whole file to Pillow
  (images).
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QThread, pyqtSignal

# --------------------------------------------------------------------------- #
# Binary discovery
# --------------------------------------------------------------------------- #

INSTALL_HINTS = {
    "Windows": (
        "Install FFmpeg and make sure it is on your PATH:\n\n"
        "    winget install Gyan.FFmpeg\n"
        "        — or —\n"
        "    choco install ffmpeg-full\n\n"
        "Then restart SwiftCut (or the terminal you launched it from) so the\n"
        "new PATH is picked up."
    ),
    "Darwin": (
        "Install FFmpeg with Homebrew:\n\n"
        "    brew install ffmpeg\n\n"
        "Then restart SwiftCut so the new PATH is picked up."
    ),
    "Linux": (
        "Install FFmpeg with your package manager, e.g.:\n\n"
        "    sudo apt install ffmpeg        # Debian / Ubuntu\n"
        "    sudo dnf install ffmpeg        # Fedora\n"
        "    sudo pacman -S ffmpeg          # Arch\n\n"
        "Then restart SwiftCut."
    ),
}

#: Extra locations to probe on Windows, where PATH is frequently not updated.
_WINDOWS_FALLBACKS = [
    r"C:\ffmpeg\bin",
    r"C:\Program Files\ffmpeg\bin",
    r"C:\ProgramData\chocolatey\bin",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\ffmpeg\bin"),
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links"),
    os.path.expandvars(r"%USERPROFILE%\scoop\shims"),
]

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mpg",
                    ".mpeg", ".wmv", ".flv", ".ts", ".m2ts", ".mts"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


class FFmpegNotFoundError(RuntimeError):
    """Raised when neither PATH nor the fallback locations contain FFmpeg."""

    def __init__(self, tool: str = "ffmpeg") -> None:
        hint = INSTALL_HINTS.get(platform.system(), INSTALL_HINTS["Linux"])
        super().__init__(f"'{tool}' was not found on this system.\n\n{hint}")
        self.tool = tool
        self.hint = hint


def _bundled_dirs() -> List[Path]:
    """Directories that may hold an FFmpeg shipped inside a frozen build.

    A packaged SwiftCut can carry its own ffmpeg/ffprobe so it works on a
    machine with nothing installed; those win over whatever is on PATH,
    because they are the binaries the build was tested against.
    """
    if not getattr(sys, "frozen", False):
        return []
    exe_dir = Path(sys.executable).resolve().parent
    return [exe_dir / "ffmpeg" / "bin", exe_dir / "ffmpeg", exe_dir,
            exe_dir / "_internal" / "ffmpeg", exe_dir / "_internal"]


def _find_tool(name: str) -> Optional[str]:
    """Locate *name*: bundled copy first, then PATH, then common install dirs."""
    exe = f"{name}.exe" if platform.system() == "Windows" else name

    for folder in _bundled_dirs():
        candidate = folder / exe
        if candidate.is_file():
            return str(candidate)

    found = shutil.which(name)
    if found:
        return found

    if platform.system() == "Windows":
        for folder in _WINDOWS_FALLBACKS:
            if not folder:
                continue
            candidate = Path(folder) / exe
            if candidate.is_file():
                return str(candidate)
    return None


def find_ffmpeg() -> Optional[str]:
    """Absolute path to the ``ffmpeg`` binary, or ``None``."""
    return _find_tool("ffmpeg")


def find_ffprobe() -> Optional[str]:
    """Absolute path to the ``ffprobe`` binary, or ``None``."""
    return _find_tool("ffprobe")


def require_ffmpeg() -> str:
    """Return the ffmpeg path or raise :class:`FFmpegNotFoundError`."""
    path = find_ffmpeg()
    if not path:
        raise FFmpegNotFoundError("ffmpeg")
    return path


def ffmpeg_version(ffmpeg: Optional[str] = None) -> str:
    """Short version banner, e.g. ``ffmpeg 6.1.1``.  Never raises."""
    exe = ffmpeg or find_ffmpeg()
    if not exe:
        return "not found"
    try:
        out = subprocess.run([exe, "-version"], capture_output=True, text=True,
                             timeout=10, **_no_window()).stdout
        first = out.splitlines()[0] if out else ""
        match = re.search(r"ffmpeg version (\S+)", first)
        return f"ffmpeg {match.group(1)}" if match else first[:60]
    except Exception:  # pragma: no cover - diagnostics only
        return "unknown version"


#: Encoders that accept ``-crf`` (constant quality). Anything else gets ``-q:v``.
CRF_ENCODERS = {"libx264", "libx265", "libvpx-vp9", "libaom-av1", "libsvtav1"}

#: Encoders that accept the x264-style ``-preset`` speed knob.
PRESET_ENCODERS = {"libx264", "libx265", "libsvtav1"}

#: Preference order when picking an encoder for the current FFmpeg build.
ENCODER_PREFERENCE = ["libx264", "libopenh264", "libx265", "mpeg4"]

_encoder_cache: dict = {}


def available_encoders(ffmpeg: Optional[str] = None) -> set:
    """Set of video encoder names this FFmpeg build can actually use.

    Minimal / LGPL FFmpeg builds ship without libx264, and passing ``-crf`` to
    an encoder that does not define it is a hard error, not a warning - so the
    encoder has to be chosen from what is really there.
    """
    exe = ffmpeg or find_ffmpeg()
    if not exe:
        return set()
    if exe in _encoder_cache:
        return _encoder_cache[exe]

    names = set()
    try:
        out = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True,
                             text=True, timeout=20, **_no_window()).stdout
        for line in out.splitlines():
            stripped = line.strip()
            if stripped.startswith("V") and " " in stripped:
                parts = stripped.split()
                if len(parts) >= 2:
                    names.add(parts[1])
    except Exception:  # pragma: no cover - diagnostics only
        pass

    _encoder_cache[exe] = names
    return names


def pick_video_encoder(ffmpeg: Optional[str] = None,
                       preferred: str = "libx264") -> str:
    """Best available encoder, preferring *preferred* then :data:`ENCODER_PREFERENCE`."""
    names = available_encoders(ffmpeg)
    if not names:
        return preferred                     # cannot tell; assume the usual build
    for candidate in [preferred, *ENCODER_PREFERENCE]:
        if candidate in names:
            return candidate
    return preferred


def crf_to_qscale(crf: int) -> int:
    """Map a CRF value (18 best .. 32 worst) onto ``-q:v`` (2 best .. 12 worst)."""
    crf = max(18, min(32, int(crf)))
    return int(round(2 + (crf - 18) * 10 / 14))


def _no_window() -> dict:
    """Keyword args that stop a console window flashing up on Windows."""
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


# --------------------------------------------------------------------------- #
# Probing
# --------------------------------------------------------------------------- #


@dataclass
class MediaInfo:
    """The handful of media properties SwiftCut actually needs."""

    path: Path
    duration: float = 0.0
    fps: float = 30.0
    width: int = 0
    height: int = 0
    has_audio: bool = False
    video_codec: str = ""
    audio_codec: str = ""
    frame_count: int = 0
    size_bytes: int = 0

    @property
    def resolution(self) -> str:
        return f"{self.width}x{self.height}" if self.width else "unknown"

    def summary(self) -> str:
        audio = self.audio_codec or "no audio"
        return (f"{self.resolution} - {self.fps:.3f} fps - "
                f"{format_timecode(self.duration)} - {self.video_codec or '?'} / {audio}")


def _parse_fraction(value: str) -> float:
    """Parse ``'30000/1001'`` (or ``'25'``) into a float; ``0.0`` on failure."""
    try:
        if "/" in value:
            num, den = value.split("/", 1)
            den_f = float(den)
            return float(num) / den_f if den_f else 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def probe_media(path: os.PathLike | str, ffprobe: Optional[str] = None) -> MediaInfo:
    """Return a :class:`MediaInfo` for *path* using ffprobe.

    Raises :class:`FFmpegNotFoundError` when ffprobe is unavailable and
    ``RuntimeError`` when the file has no decodable video stream.
    """
    src = Path(path)
    exe = ffprobe or find_ffprobe()
    if not exe:
        raise FFmpegNotFoundError("ffprobe")

    cmd = [exe, "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", str(src)]
    proc = subprocess.run(cmd, capture_output=True, text=True, **_no_window())
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {src.name}: {proc.stderr.strip()[:400]}")

    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise RuntimeError(f"{src.name} contains no video stream.")

    fps = _parse_fraction(video.get("avg_frame_rate", "")) or \
        _parse_fraction(video.get("r_frame_rate", "")) or 30.0

    duration = 0.0
    for candidate in (fmt.get("duration"), video.get("duration")):
        try:
            duration = float(candidate)
            if duration > 0:
                break
        except (TypeError, ValueError):
            continue

    try:
        frame_count = int(video.get("nb_frames") or 0)
    except (TypeError, ValueError):
        frame_count = 0
    if frame_count <= 0 and duration > 0:
        frame_count = int(round(duration * fps))

    return MediaInfo(
        path=src,
        duration=duration,
        fps=fps if fps > 0 else 30.0,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        has_audio=audio is not None,
        video_codec=video.get("codec_name", ""),
        audio_codec=(audio or {}).get("codec_name", ""),
        frame_count=frame_count,
        size_bytes=src.stat().st_size if src.exists() else 0,
    )


# --------------------------------------------------------------------------- #
# Formatting helpers
# --------------------------------------------------------------------------- #


#: Guards against binary float error, e.g. frame 84 at 30 fps is 2.7999...s.
_EPS = 1e-6


def format_timecode(seconds: float, with_ms: bool = False) -> str:
    """``93.5`` -> ``00:01:33`` (or ``00:01:33.500`` with *with_ms*)."""
    seconds = max(0.0, float(seconds))
    if with_ms:
        # Decompose from whole milliseconds so 2.9999996 cannot render as .1000.
        total_ms = int(round(seconds * 1000.0))
        secs, millis = divmod(total_ms, 1000)
        hours, rem = divmod(secs, 3600)
        minutes, secs = divmod(rem, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"
    hours, rem = divmod(int(seconds + _EPS), 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_frame_stamp(seconds: float, fps: float) -> str:
    """``hh-mm-ss-ff`` stamp used for snapshot filenames."""
    seconds = max(0.0, float(seconds))
    fps = float(fps) if fps and fps > 0 else 30.0
    whole = int(seconds + _EPS)
    # Round rather than truncate: the incoming value is frame_index / fps and
    # lands a hair below the true boundary for most frame rates.
    frame = int(round((seconds - whole) * fps))
    frame = max(0, min(frame, max(1, int(round(fps))) - 1))
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}-{minutes:02d}-{secs:02d}-{frame:02d}"


def format_size(num_bytes: float) -> str:
    """Human readable byte size."""
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if abs(value) < 1024.0 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} GB"


def unique_path(path: Path) -> Path:
    """Return *path*, or ``name_1.ext`` / ``name_2.ext`` if it already exists."""
    if not path.exists():
        return path
    stem, suffix, parent = path.stem, path.suffix, path.parent
    index = 1
    while True:
        candidate = parent / f"{stem}_{index}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def sanitize_stem(name: str) -> str:
    """Strip characters that are illegal in filenames on Windows."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return cleaned or "output"


# --------------------------------------------------------------------------- #
# Filter construction
# --------------------------------------------------------------------------- #

#: Presets exposed in the sidebar. Value is the playback multiplier.
SPEED_PRESETS = [("0.5x", 0.5), ("1x", 1.0), ("2x", 2.0), ("4x", 4.0), ("8x", 8.0)]

#: Resolution dropdown: label -> target height (0 keeps the source height).
RESOLUTION_PRESETS = [("Original", 0), ("1080p", 1080), ("720p", 720), ("480p", 480)]

#: Quality balance presets -> (crf, x264 preset, description).
QUALITY_PRESETS = {
    "Web Fast":         (28, "veryfast", "Smaller files, quick encode - good for sharing."),
    "Balanced":         (23, "medium",   "Sensible default for most footage."),
    "Archival Quality": (18, "slow",     "Near-transparent quality, large files."),
    "Custom":           (23, "medium",   "Drive CRF and preset yourself."),
}

X264_PRESETS = ["ultrafast", "superfast", "veryfast", "faster", "fast",
                "medium", "slow", "slower", "veryslow"]

AUDIO_MODES = ("resample", "mute", "drop_pitch")


def atempo_chain(speed: float) -> List[str]:
    """Decompose *speed* into ``atempo`` factors within FFmpeg's 0.5-2.0 range.

    ``atempo`` only accepts 0.5-2.0, so 8x becomes ``atempo=2,atempo=2,atempo=2``.
    """
    if speed <= 0:
        raise ValueError("speed must be positive")
    factors: List[float] = []
    remaining = float(speed)
    while remaining > 2.0:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        factors.append(0.5)
        remaining *= 2.0
    factors.append(remaining)
    return [f"atempo={f:.6f}".rstrip("0").rstrip(".") for f in factors]


def build_video_filters(speed: float = 1.0, scale_height: int = 0,
                        fps_cap: float = 0.0) -> List[str]:
    """Video filter chain for speed/scale, as a list of filter strings."""
    chain: List[str] = []
    if scale_height and scale_height > 0:
        # -2 keeps the aspect ratio and guarantees an even width for yuv420p.
        chain.append(f"scale=-2:{int(scale_height)}")
    if abs(speed - 1.0) > 1e-6:
        chain.append(f"setpts={1.0 / speed:.6f}*PTS")
    if fps_cap and fps_cap > 0:
        chain.append(f"fps={fps_cap:g}")
    return chain


def build_audio_filters(speed: float = 1.0, mode: str = "resample") -> List[str]:
    """Audio filter chain.  ``drop_pitch`` resamples so pitch shifts with speed."""
    if abs(speed - 1.0) <= 1e-6:
        return []
    if mode == "drop_pitch":
        # Re-stamp the samples: faster playback, chipmunk pitch (classic effect).
        return [f"asetrate=48000*{speed:.6f}", "aresample=48000", "atempo=1"]
    return atempo_chain(speed)


# --------------------------------------------------------------------------- #
# Encode tasks
# --------------------------------------------------------------------------- #

#: Placeholder replaced by the worker with a generated concat list file.
CONCAT_LIST_TOKEN = "@SWIFTCUT_CONCAT_LIST@"


@dataclass
class EncodeTask:
    """One FFmpeg invocation plus the metadata needed to report progress."""

    label: str
    args: List[str]
    output: Path
    out_duration: float = 0.0
    concat_inputs: Optional[List[Path]] = None
    cleanup: List[Path] = field(default_factory=list)

    def command(self, ffmpeg: str) -> List[str]:
        return [ffmpeg, *self.args]

    def pretty(self, ffmpeg: str = "ffmpeg") -> str:
        parts = [Path(ffmpeg).stem, *self.args]
        return " ".join(f'"{p}"' if " " in str(p) else str(p) for p in parts)


@dataclass
class ExportSettings:
    """Everything the sidebar can configure for a video export."""

    speed: float = 1.0
    audio_mode: str = "resample"          # resample | mute | drop_pitch
    scale_height: int = 0                 # 0 = keep original
    crf: int = 23
    preset: str = "medium"
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    audio_bitrate: str = "192k"
    container: str = ".mp4"

    def clamped_crf(self) -> int:
        return max(0, min(51, int(self.crf)))


_BASE_FLAGS = ["-hide_banner", "-nostdin", "-loglevel", "error",
               "-progress", "pipe:1", "-nostats", "-y"]


def build_clip_task(src: Path, dst: Path, settings: ExportSettings,
                    start: Optional[float] = None,
                    duration: Optional[float] = None,
                    has_audio: bool = True,
                    label: str = "") -> EncodeTask:
    """Build a single re-encode task: optional trim + speed + scale + CRF.

    Input-side ``-ss``/``-t`` is used: modern FFmpeg seeks accurately there and
    decodes far less of the file than output-side seeking would.
    """
    args: List[str] = list(_BASE_FLAGS)

    if start is not None and start > 0:
        args += ["-ss", f"{start:.3f}"]
    if duration is not None and duration > 0:
        args += ["-t", f"{duration:.3f}"]
    args += ["-i", str(src)]

    vf = build_video_filters(settings.speed, settings.scale_height)
    if vf:
        args += ["-vf", ",".join(vf)]

    mute = settings.audio_mode == "mute" or not has_audio
    if mute:
        args += ["-an"]
    else:
        af = build_audio_filters(settings.speed, settings.audio_mode)
        if af:
            args += ["-af", ",".join(af)]

    args += ["-c:v", settings.video_codec]
    # Only pass quality flags the chosen encoder actually defines; FFmpeg
    # aborts with "Unrecognized option" rather than warning otherwise.
    if settings.video_codec in CRF_ENCODERS:
        args += ["-crf", str(settings.clamped_crf())]
    else:
        args += ["-q:v", str(crf_to_qscale(settings.crf))]
    if settings.video_codec in PRESET_ENCODERS:
        args += ["-preset", settings.preset]
    args += ["-pix_fmt", "yuv420p"]

    if not mute:
        args += ["-c:a", settings.audio_codec, "-b:a", settings.audio_bitrate]

    # Reset timestamps so trimmed clips start at zero, and put the moov atom
    # first so the result streams / scrubs immediately.
    args += ["-avoid_negative_ts", "make_zero", "-movflags", "+faststart", str(dst)]

    src_duration = duration if duration else 0.0
    out_duration = src_duration / settings.speed if src_duration else 0.0
    return EncodeTask(label=label or dst.name, args=args, output=dst,
                      out_duration=out_duration)


def build_concat_task(parts: Sequence[Path], dst: Path, out_duration: float = 0.0,
                      label: str = "") -> EncodeTask:
    """Stitch already-encoded *parts* together with the concat demuxer.

    All parts share one encoder configuration, so this is a stream copy: fast
    and lossless.
    """
    args = list(_BASE_FLAGS) + [
        "-f", "concat", "-safe", "0", "-i", CONCAT_LIST_TOKEN,
        "-c", "copy", "-movflags", "+faststart", str(dst),
    ]
    return EncodeTask(label=label or f"Merge -> {dst.name}", args=args, output=dst,
                      out_duration=out_duration, concat_inputs=list(parts),
                      cleanup=list(parts))


def build_export_plan(src: Path, out_dir: Path, settings: ExportSettings,
                      segments: Sequence[Tuple[float, float]],
                      merge: bool, has_audio: bool = True,
                      source_duration: float = 0.0,
                      stem: Optional[str] = None) -> List[EncodeTask]:
    """Turn the UI state into an ordered list of FFmpeg tasks.

    * no segments            -> a single whole-file task
    * segments, merge=False  -> one ``*_clip_01.mp4`` per segment
    * segments, merge=True   -> temp parts, then one concatenated output
    """
    out_dir = Path(out_dir)
    base = sanitize_stem(stem or src.stem)
    ext = settings.container
    tag_bits = []
    if abs(settings.speed - 1.0) > 1e-6:
        tag_bits.append(f"{settings.speed:g}x".replace(".", "p"))
    if settings.scale_height:
        tag_bits.append(f"{settings.scale_height}p")
    tag = ("_" + "_".join(tag_bits)) if tag_bits else ""

    ordered = sorted(((float(a), float(b)) for a, b in segments), key=lambda s: s[0])

    if not ordered:
        dst = unique_path(out_dir / f"{base}{tag or '_swiftcut'}{ext}")
        return [build_clip_task(src, dst, settings, None,
                                source_duration or None, has_audio,
                                label=f"Export -> {dst.name}")]

    if not merge:
        tasks: List[EncodeTask] = []
        for index, (start, end) in enumerate(ordered, start=1):
            dst = unique_path(out_dir / f"{base}_clip_{index:02d}{tag}{ext}")
            tasks.append(build_clip_task(
                src, dst, settings, start, max(end - start, 0.0), has_audio,
                label=f"Clip {index:02d} -> {dst.name}"))
        return tasks

    temp_dir = Path(tempfile.mkdtemp(prefix="swiftcut_merge_"))
    parts: List[Path] = []
    tasks = []
    for index, (start, end) in enumerate(ordered, start=1):
        part = temp_dir / f"part_{index:03d}{ext}"
        parts.append(part)
        tasks.append(build_clip_task(
            src, part, settings, start, max(end - start, 0.0), has_audio,
            label=f"Encode part {index:02d}/{len(ordered)}"))

    total = sum(max(end - start, 0.0) for start, end in ordered) / settings.speed
    dst = unique_path(out_dir / f"{base}_merged{tag}{ext}")
    merge_task = build_concat_task(parts, dst, total, label=f"Merge -> {dst.name}")
    merge_task.cleanup = parts + [temp_dir]
    tasks.append(merge_task)
    return tasks


def build_snapshot_task(src: Path, dst: Path, at_seconds: float,
                        lossless: bool = True) -> EncodeTask:
    """Extract a single frame with FFmpeg (used as a fallback for exotic codecs)."""
    args = list(_BASE_FLAGS) + ["-ss", f"{at_seconds:.3f}", "-i", str(src),
                                "-frames:v", "1"]
    if not lossless:
        args += ["-q:v", "2"]
    args += [str(dst)]
    return EncodeTask(label=f"Snapshot -> {dst.name}", args=args, output=dst)


# --------------------------------------------------------------------------- #
# Workers
# --------------------------------------------------------------------------- #

_TIME_RE = re.compile(r"out_time=(\d+):(\d\d):(\d\d\.\d+)")


class FFmpegWorker(QThread):
    """Runs a list of :class:`EncodeTask` sequentially in a background thread.

    Signals are delivered to the GUI thread by Qt's queued connections, so the
    window never blocks while encoding.
    """

    log = pyqtSignal(str)
    progress = pyqtSignal(int)            # 0-100 across the whole job
    status = pyqtSignal(str)              # short one-liner for the status bar
    file_done = pyqtSignal(str)           # path of each finished output
    finished_job = pyqtSignal(bool, str)  # success, summary

    def __init__(self, tasks: Iterable[EncodeTask], ffmpeg: Optional[str] = None,
                 parent=None) -> None:
        super().__init__(parent)
        self._tasks = list(tasks)
        self._ffmpeg = ffmpeg or find_ffmpeg()
        self._proc: Optional[subprocess.Popen] = None
        self._cancelled = False

    # -- control ---------------------------------------------------------- #

    def cancel(self) -> None:
        """Ask the job to stop; the running FFmpeg child is terminated."""
        self._cancelled = True
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:  # pragma: no cover - process already gone
                pass

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    # -- execution -------------------------------------------------------- #

    def run(self) -> None:  # noqa: D102 - QThread entry point
        if not self._ffmpeg:
            self.finished_job.emit(False, "FFmpeg is not available.")
            return
        if not self._tasks:
            self.finished_job.emit(False, "Nothing to export.")
            return

        total = len(self._tasks)
        produced: List[Path] = []
        cleanup: List[Path] = []

        for index, task in enumerate(self._tasks):
            if self._cancelled:
                break
            self.status.emit(f"[{index + 1}/{total}] {task.label}")
            self.log.emit(f"$ {task.pretty(self._ffmpeg)}")
            try:
                task.output.parent.mkdir(parents=True, exist_ok=True)
                ok, message = self._run_task(task, index, total)
            except Exception as exc:  # pragma: no cover - defensive
                ok, message = False, f"{type(exc).__name__}: {exc}"

            cleanup.extend(task.cleanup)

            if self._cancelled:
                break
            if not ok:
                self._purge(cleanup)
                self.progress.emit(0)
                self.finished_job.emit(False, f"{task.label} failed - {message}")
                return

            produced.append(task.output)
            size = task.output.stat().st_size if task.output.exists() else 0
            self.log.emit(f"  -> {task.output.name}  ({format_size(size)})")
            self.file_done.emit(str(task.output))
            self.progress.emit(int(round((index + 1) / total * 100)))

        self._purge(cleanup)

        if self._cancelled:
            self.progress.emit(0)
            self.finished_job.emit(False, "Cancelled.")
            return

        kept = [p for p in produced if p.exists()]
        self.progress.emit(100)
        self.finished_job.emit(
            True, f"Done - {len(kept)} file(s) written to {kept[0].parent}"
            if kept else "Done.")

    # -- internals -------------------------------------------------------- #

    def _run_task(self, task: EncodeTask, index: int, total: int) -> Tuple[bool, str]:
        args = list(task.args)
        list_file: Optional[Path] = None

        if task.concat_inputs:
            missing = [p for p in task.concat_inputs if not Path(p).exists()]
            if missing:
                return False, f"missing intermediate part {missing[0].name}"
            list_file = self._write_concat_list(task.concat_inputs)
            args = [str(list_file) if a == CONCAT_LIST_TOKEN else a for a in args]

        cmd = [self._ffmpeg, *args]
        self._proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1, **_no_window())

        errors: List[str] = []
        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            line = line.strip()
            if not line:
                continue
            if line.startswith("out_time="):
                match = _TIME_RE.match(line)
                if match and task.out_duration > 0:
                    hours, minutes, seconds = match.groups()
                    done = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
                    frac = max(0.0, min(1.0, done / task.out_duration))
                    overall = (index + frac) / total
                    self.progress.emit(int(round(overall * 100)))
            elif line.startswith(("frame=", "fps=", "bitrate=", "total_size=",
                                  "out_time_ms=", "out_time_us=", "speed=",
                                  "dup_frames=", "drop_frames=", "stream_",
                                  "progress=")):
                continue  # other -progress keys, nothing to show
            else:
                errors.append(line)
                self.log.emit(f"  ! {line}")

        returncode = self._proc.wait()
        self._proc = None

        if list_file and list_file.exists():
            try:
                list_file.unlink()
                list_file.parent.rmdir()
            except OSError:
                pass

        if self._cancelled:
            self._remove(task.output)
            return False, "cancelled"
        if returncode != 0:
            self._remove(task.output)
            detail = errors[-1] if errors else f"exit code {returncode}"
            return False, detail
        if not task.output.exists():
            return False, "no output file was produced"
        return True, ""

    @staticmethod
    def _write_concat_list(parts: Sequence[Path]) -> Path:
        """Write a concat demuxer list file; returns its path."""
        folder = Path(tempfile.mkdtemp(prefix="swiftcut_list_"))
        list_file = folder / "concat.txt"
        with list_file.open("w", encoding="utf-8") as handle:
            for part in parts:
                # The demuxer wants forward slashes and single-quote escaping.
                safe = str(Path(part).resolve()).replace("\\", "/").replace("'", r"'\''")
                handle.write(f"file '{safe}'\n")
        return list_file

    @staticmethod
    def _remove(path: Path) -> None:
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass

    def _purge(self, paths: Iterable[Path]) -> None:
        """Delete intermediate parts and their temp directories."""
        for path in paths:
            try:
                p = Path(path)
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                elif p.exists():
                    p.unlink()
            except OSError:
                pass


# --------------------------------------------------------------------------- #
# Image batch worker
# --------------------------------------------------------------------------- #


@dataclass
class ImageSettings:
    """Options for the batch image compressor."""

    output_format: str = "Keep original"   # Keep original | JPEG | PNG | WebP
    quality: int = 80                      # 1-100
    max_width: int = 0                     # 0 = do not resize
    strip_metadata: bool = True
    suffix: str = "_min"


_FORMAT_EXTENSIONS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}


class ImageBatchWorker(QThread):
    """Compresses / converts a list of images with Pillow, off the GUI thread."""

    log = pyqtSignal(str)
    progress = pyqtSignal(int)
    status = pyqtSignal(str)
    file_done = pyqtSignal(str)
    finished_job = pyqtSignal(bool, str)

    def __init__(self, files: Iterable[os.PathLike | str], out_dir: os.PathLike | str,
                 settings: ImageSettings, parent=None) -> None:
        super().__init__(parent)
        self._files = [Path(f) for f in files]
        self._out_dir = Path(out_dir)
        self._settings = settings
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def run(self) -> None:  # noqa: D102
        try:
            from PIL import Image, ImageOps
        except ImportError:
            self.finished_job.emit(
                False, "Pillow is required for image compression (pip install Pillow).")
            return

        if not self._files:
            self.finished_job.emit(False, "No images selected.")
            return

        self._out_dir.mkdir(parents=True, exist_ok=True)
        total = len(self._files)
        before = after = 0
        written = 0

        for index, src in enumerate(self._files):
            if self._cancelled:
                break
            self.status.emit(f"[{index + 1}/{total}] {src.name}")
            try:
                dst, in_bytes, out_bytes = self._process_one(src, Image, ImageOps)
            except Exception as exc:
                self.log.emit(f"  ! {src.name}: {type(exc).__name__}: {exc}")
                self.progress.emit(int(round((index + 1) / total * 100)))
                continue

            before += in_bytes
            after += out_bytes
            written += 1
            saved = (1 - out_bytes / in_bytes) * 100 if in_bytes else 0.0
            self.log.emit(f"  -> {dst.name}  {format_size(in_bytes)} -> "
                          f"{format_size(out_bytes)}  ({saved:+.1f}%)")
            self.file_done.emit(str(dst))
            self.progress.emit(int(round((index + 1) / total * 100)))

        if self._cancelled:
            self.progress.emit(0)
            self.finished_job.emit(False, "Cancelled.")
            return

        overall = (1 - after / before) * 100 if before else 0.0
        self.progress.emit(100)
        self.finished_job.emit(
            True,
            f"Compressed {written}/{total} image(s): {format_size(before)} -> "
            f"{format_size(after)} ({overall:+.1f}%)")

    # -- internals -------------------------------------------------------- #

    def _process_one(self, src: Path, Image, ImageOps) -> Tuple[Path, int, int]:
        cfg = self._settings
        in_bytes = src.stat().st_size

        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img) or img

            target = cfg.output_format.upper()
            if target in ("KEEP ORIGINAL", ""):
                fmt = (img.format or "PNG").upper()
                fmt = "JPEG" if fmt in ("JPG", "MPO") else fmt
                if fmt not in _FORMAT_EXTENSIONS:
                    fmt = "PNG"
            else:
                fmt = "WEBP" if target == "WEBP" else target

            if cfg.max_width and img.width > cfg.max_width:
                ratio = cfg.max_width / img.width
                new_size = (cfg.max_width, max(1, int(round(img.height * ratio))))
                img = img.resize(new_size, Image.LANCZOS)

            params: dict = {}
            if fmt == "JPEG":
                if img.mode in ("RGBA", "LA", "P"):
                    flat = Image.new("RGB", img.size, (255, 255, 255))
                    rgba = img.convert("RGBA")
                    flat.paste(rgba, mask=rgba.split()[-1])
                    img = flat
                elif img.mode != "RGB":
                    img = img.convert("RGB")
                params = {"quality": cfg.quality, "optimize": True,
                          "progressive": True, "subsampling": "4:2:0"}
            elif fmt == "WEBP":
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
                params = {"quality": cfg.quality, "method": 6}
                if cfg.quality >= 100:
                    params = {"lossless": True, "method": 6}
            else:  # PNG
                # PNG is lossless, so "quality" drives palette quantisation -
                # the only way to make a PNG meaningfully smaller.
                if cfg.quality < 95 and img.mode in ("RGB", "RGBA", "P"):
                    colors = max(8, min(256, int(cfg.quality / 100 * 256) or 8))
                    img = img.convert("RGBA" if img.mode == "RGBA" else "RGB")
                    img = img.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
                params = {"optimize": True, "compress_level": 9}

            if not cfg.strip_metadata:
                exif = img.info.get("exif")
                if exif and fmt in ("JPEG", "WEBP"):
                    params["exif"] = exif

            ext = _FORMAT_EXTENSIONS[fmt]
            dst = unique_path(self._out_dir / f"{sanitize_stem(src.stem)}{cfg.suffix}{ext}")
            img.save(dst, format=fmt, **params)

        return dst, in_bytes, dst.stat().st_size
