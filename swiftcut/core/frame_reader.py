"""Frame-accurate video reading and a background decoder thread.

Two layers live here:

``FrameReader``
    A thin, synchronous wrapper around :class:`cv2.VideoCapture` that can jump
    to an arbitrary frame *index* without drifting.  OpenCV's ``POS_FRAMES``
    seek is only approximate on long-GOP codecs, so every seek is verified and
    corrected by decoding forward to the exact frame.

``DecoderThread``
    Owns a ``FrameReader`` and services seek/play requests on its own thread,
    so decoding never blocks the GUI.  It emits ready-to-paint ``QImage``
    objects (deep-copied, so they outlive the numpy buffer they came from).
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

#: Decoding forward is cheaper than seeking for short jumps.
FORWARD_DECODE_LIMIT = 24

#: How far back to re-seek when OpenCV overshoots the requested frame.
SEEK_BACKOFF_FRAMES = 90

#: Upper bound on how many frames a second we try to decode and paint during
#: playback. Beyond this, fast playback skips frames instead of falling behind:
#: 20x on 30 fps footage would otherwise need 600 decoded frames per second.
MAX_DISPLAY_FPS = 30.0


def bgr_to_qimage(frame: np.ndarray) -> QImage:
    """Convert an OpenCV BGR frame to a self-owning :class:`QImage`.

    The ``.copy()`` is essential: without it the QImage would point at the
    numpy buffer, which is reused by the next ``VideoCapture.read()``.
    """
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    rgb = np.ascontiguousarray(rgb)
    height, width, _ = rgb.shape
    image = QImage(rgb.data, width, height, width * 3, QImage.Format.Format_RGB888)
    return image.copy()


class FrameReader:
    """Random-access, frame-exact reader for a single video file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._cap = cv2.VideoCapture(str(self.path))
        if not self._cap.isOpened():
            raise RuntimeError(f"OpenCV could not open {self.path.name}")

        self.fps = float(self._cap.get(cv2.CAP_PROP_FPS)) or 30.0
        if not (0.1 < self.fps < 1000):
            self.fps = 30.0
        self.width = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        count = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.frame_count = count if count > 0 else 0

        self._pos = -1                       # index of the last decoded frame
        self._last: Optional[np.ndarray] = None
        self._closed = False

    # -- properties -------------------------------------------------------- #

    @property
    def duration(self) -> float:
        """Duration in seconds derived from the frame count and fps."""
        return self.frame_count / self.fps if self.frame_count else 0.0

    @property
    def last_index(self) -> int:
        return max(0, self.frame_count - 1)

    @property
    def position(self) -> int:
        """Index of the most recently decoded frame (``-1`` before the first)."""
        return self._pos

    def time_for_frame(self, index: int) -> float:
        return max(0, index) / self.fps

    def frame_for_time(self, seconds: float) -> int:
        return self.clamp(int(round(max(0.0, seconds) * self.fps)))

    def clamp(self, index: int) -> int:
        if self.frame_count:
            return max(0, min(self.last_index, int(index)))
        return max(0, int(index))

    # -- reading ----------------------------------------------------------- #

    def read_at(self, index: int) -> Optional[np.ndarray]:
        """Return the frame at *index* (BGR), or ``None`` past the end."""
        if self._closed:
            return None
        index = self.clamp(index)

        if index == self._pos and self._last is not None:
            return self._last
        if self._pos < index <= self._pos + FORWARD_DECODE_LIMIT:
            return self._decode_forward_to(index)
        return self._seek_to(index)

    def read_next(self) -> Optional[np.ndarray]:
        """Decode the next sequential frame; ``None`` at end of stream."""
        if self._closed:
            return None
        ok, frame = self._cap.read()
        if not ok or frame is None:
            return None
        self._pos += 1
        self._last = frame
        return frame

    def grab_next(self) -> bool:
        """Skip one frame without decoding it (used to catch up in playback)."""
        if self._closed:
            return False
        ok = self._cap.grab()
        if ok:
            self._pos += 1
            self._last = None
        return ok

    # -- internals --------------------------------------------------------- #

    def _decode_forward_to(self, index: int) -> Optional[np.ndarray]:
        frame = self._last
        while self._pos < index:
            ok, decoded = self._cap.read()
            if not ok or decoded is None:
                # Past the real end of the file - remember where it actually is.
                if self._pos >= 0:
                    self.frame_count = self._pos + 1
                return self._last
            self._pos += 1
            frame = decoded
        self._last = frame
        return frame

    def _seek_to(self, index: int) -> Optional[np.ndarray]:
        target = index
        for attempt in range(2):
            request = target if attempt == 0 else max(0, target - SEEK_BACKOFF_FRAMES)
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, float(request))
            actual = int(self._cap.get(cv2.CAP_PROP_POS_FRAMES))
            self._pos = actual - 1
            self._last = None
            if actual <= target:
                return self._decode_forward_to(target)
        # Container refuses to seek backwards accurately: rewind and walk.
        self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0.0)
        self._pos = -1
        self._last = None
        return self._decode_forward_to(target)

    # -- lifecycle --------------------------------------------------------- #

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._last = None
            try:
                self._cap.release()
            except Exception:  # pragma: no cover - release is best effort
                pass

    def __enter__(self) -> "FrameReader":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


# --------------------------------------------------------------------------- #
# Decoder thread
# --------------------------------------------------------------------------- #

_IDLE, _SEEK, _PLAY, _QUIT = range(4)


class DecoderThread(QThread):
    """Serves frame requests for one video on a background thread."""

    frameReady = pyqtSignal(int, QImage)   # frame index, image
    playbackEnded = pyqtSignal()
    opened = pyqtSignal(int, float, int, int)  # frame_count, fps, width, height
    error = pyqtSignal(str)

    def __init__(self, path: str | Path, parent=None) -> None:
        super().__init__(parent)
        self._path = Path(path)
        self._reader: Optional[FrameReader] = None

        self._lock = threading.Condition()
        self._mode = _IDLE
        self._target = 0
        self._play_from: Optional[int] = None
        self._loop_range: Optional[Tuple[int, int]] = None
        self._speed = 1.0

    # -- public API (called from the GUI thread) --------------------------- #

    def seek_to(self, index: int) -> None:
        """Request the frame at *index*; supersedes any pending request."""
        with self._lock:
            if self._mode == _QUIT:
                return
            self._mode = _SEEK
            self._target = int(index)
            self._lock.notify()

    def start_playback(self, from_index: Optional[int] = None,
                       loop_range: Optional[Tuple[int, int]] = None) -> None:
        with self._lock:
            if self._mode == _QUIT:
                return
            self._mode = _PLAY
            self._play_from = None if from_index is None else int(from_index)
            self._loop_range = loop_range
            self._lock.notify()

    def set_speed(self, speed: float) -> None:
        """Set the playback rate multiplier; takes effect while already playing."""
        with self._lock:
            self._speed = max(0.05, float(speed))

    @property
    def speed(self) -> float:
        with self._lock:
            return self._speed

    def pause(self) -> None:
        with self._lock:
            if self._mode == _PLAY:
                self._mode = _IDLE
                self._lock.notify()

    def shutdown(self) -> None:
        """Stop the thread and release the capture.  Safe to call twice."""
        with self._lock:
            self._mode = _QUIT
            self._lock.notify_all()
        self.wait(3000)
        if self.isRunning():  # pragma: no cover - last resort
            self.terminate()
            self.wait(1000)

    # -- thread body ------------------------------------------------------- #

    def run(self) -> None:  # noqa: D102
        try:
            self._reader = FrameReader(self._path)
        except Exception as exc:
            self.error.emit(str(exc))
            return

        reader = self._reader
        self.opened.emit(reader.frame_count, reader.fps, reader.width, reader.height)

        # Show the first frame immediately so the canvas is never blank.
        self._emit_frame(0)

        try:
            while True:
                with self._lock:
                    while self._mode == _IDLE:
                        self._lock.wait()
                    mode = self._mode
                    target = self._target
                    play_from = self._play_from
                    self._play_from = None
                    loop_range = self._loop_range

                if mode == _QUIT:
                    break
                if mode == _SEEK:
                    self._emit_frame(target)
                    with self._lock:
                        # Only go idle if no newer request arrived meanwhile.
                        if self._mode == _SEEK and self._target == target:
                            self._mode = _IDLE
                elif mode == _PLAY:
                    self._play(play_from, loop_range)
        finally:
            reader.close()
            self._reader = None

    # -- internals --------------------------------------------------------- #

    def _emit_frame(self, index: int) -> int:
        reader = self._reader
        if reader is None:
            return -1
        frame = reader.read_at(index)
        if frame is None:
            return -1
        self.frameReady.emit(reader.position, bgr_to_qimage(frame))
        return reader.position

    @staticmethod
    def _pacing(fps: float, speed: float) -> Tuple[int, float]:
        """Return ``(frames_to_advance, delay)`` honouring *speed*.

        Below :data:`MAX_DISPLAY_FPS` every frame is shown and only the delay
        changes, which keeps slow motion perfectly smooth. Above it, frames are
        skipped instead - 8x playback shows every 8th frame at a steady 30 fps
        rather than trying (and failing) to decode 240 a second.
        """
        fps = fps if fps and fps > 0 else 30.0
        speed = max(0.05, float(speed))
        needed = fps * speed
        if needed <= MAX_DISPLAY_FPS:
            return 1, 1.0 / needed
        step = max(1, int(round(needed / MAX_DISPLAY_FPS)))
        return step, step / needed

    def _play(self, from_index: Optional[int], loop_range: Optional[Tuple[int, int]]) -> None:
        """Decode sequentially, pacing to the source frame rate times the speed."""
        reader = self._reader
        if reader is None:
            return

        if from_index is not None and from_index != reader.position:
            reader.read_at(from_index)

        stop_at = loop_range[1] if loop_range else None
        with self._lock:
            speed = self._speed
        step, interval = self._pacing(reader.fps, speed)
        next_due = time.perf_counter()

        while True:
            with self._lock:
                if self._mode != _PLAY:
                    return  # paused, re-seeked or quitting - let run() re-dispatch
                if self._speed != speed:
                    # The rate was changed mid-playback: re-pace from now.
                    speed = self._speed
                    step, interval = self._pacing(reader.fps, speed)
                    next_due = time.perf_counter()

            # Skip the frames this rate asks us to jump over.
            exhausted = False
            for _ in range(step - 1):
                if not reader.grab_next():
                    exhausted = True
                    break
            if exhausted:
                break

            frame = reader.read_next()
            if frame is None:
                break
            index = reader.position
            self.frameReady.emit(index, bgr_to_qimage(frame))

            if stop_at is not None and index >= stop_at:
                break

            next_due += interval
            slack = next_due - time.perf_counter()
            if slack > 0:
                time.sleep(slack)
            else:
                # Running behind: drop whole frames rather than accumulate lag.
                behind = int(-slack / interval) if interval > 0 else 0
                for _ in range(min(behind * step, 300)):
                    if not reader.grab_next():
                        break
                next_due = time.perf_counter()

        with self._lock:
            if self._mode == _PLAY:
                self._mode = _IDLE
        self.playbackEnded.emit()
