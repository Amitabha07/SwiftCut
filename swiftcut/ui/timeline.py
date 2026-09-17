"""Interactive multi-segment timeline widget.

Everything is drawn by hand in :meth:`TimelineWidget.paintEvent` so the ruler,
the segment boxes, their drag handles and the playhead share one coordinate
system and stay pixel-consistent at any width.

Interaction model
-----------------
* click / drag on empty track or on the ruler  -> scrub the playhead
* drag a segment's body                        -> move the whole segment
* drag a segment's left/right handle           -> trim that edge
* ``Delete``                                   -> remove the selected segment

All edits snap to frame boundaries, and edges magnet-snap to the playhead and
to neighbouring segment edges when they come within a few pixels.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient,
                         QPainter, QPainterPath, QPen, QPolygonF)
from PyQt6.QtWidgets import QSizePolicy, QWidget

from ..core.ffmpeg_engine import format_timecode
from .styles import COLORS, qcolor, segment_color

# Layout constants (device-independent pixels).
PAD_X = 14
PAD_TOP = 6
RULER_H = 20
TRACK_GAP = 8
TRACK_H = 58
PAD_BOTTOM = 10
HANDLE_W = 7.0
GRAB_PX = 9.0
MAGNET_PX = 6.0
MIN_SEGMENT_SEC = 0.04

_TICK_STEPS = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300,
               600, 900, 1800, 3600, 7200]

# Drag modes
_NONE, _SCRUB, _MOVE, _TRIM_L, _TRIM_R = range(5)


@dataclass
class Segment:
    """One ``[in, out]`` range, in seconds."""

    start: float
    end: float
    color_index: int = 0

    def __post_init__(self) -> None:
        if self.end < self.start:
            self.start, self.end = self.end, self.start

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def as_tuple(self) -> Tuple[float, float]:
        return (self.start, self.end)

    def label(self, index: int) -> str:
        return (f"#{index + 1}  {format_timecode(self.start, True)} - "
                f"{format_timecode(self.end, True)}")


class TimelineWidget(QWidget):
    """Draggable, multi-range timeline with a playhead."""

    playheadMoved = pyqtSignal(float)     # user scrubbed (seconds)
    segmentsChanged = pyqtSignal()        # added / removed / edited
    selectionChanged = pyqtSignal(int)    # selected index, -1 for none

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._duration = 0.0
        self._fps = 30.0
        self._playhead = 0.0
        self._segments: List[Segment] = []
        self._selected = -1
        self._color_cursor = 0

        self._drag = _NONE
        self._drag_index = -1
        self._grab_offset = 0.0
        self._hover_index = -1

        self.setMinimumHeight(PAD_TOP + RULER_H + TRACK_GAP + TRACK_H + PAD_BOTTOM)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    @property
    def duration(self) -> float:
        return self._duration

    @property
    def playhead(self) -> float:
        return self._playhead

    @property
    def selected_index(self) -> int:
        return self._selected

    def segments(self) -> List[Segment]:
        """Snapshot of the segments, in the order they were added.

        Copies are returned on purpose: callers read them to build exports and
        labels, and must not be able to mutate the widget's state behind its
        back (which would skip the repaint and the ``segmentsChanged`` signal).
        """
        return [Segment(s.start, s.end, s.color_index) for s in self._segments]

    def sorted_ranges(self) -> List[Tuple[float, float]]:
        """``[(in, out), ...]`` sorted by start time - what the exporter wants."""
        return sorted((s.as_tuple() for s in self._segments), key=lambda r: r[0])

    def total_selected_duration(self) -> float:
        return sum(s.duration for s in self._segments)

    def set_media(self, duration: float, fps: float) -> None:
        """Bind the widget to a newly opened clip and reset all state."""
        self._duration = max(0.0, float(duration))
        self._fps = float(fps) if fps and fps > 0 else 30.0
        self._playhead = 0.0
        self._segments.clear()
        self._selected = -1
        self._color_cursor = 0
        self.selectionChanged.emit(-1)
        self.segmentsChanged.emit()
        self.update()

    def clear_media(self) -> None:
        self.set_media(0.0, 30.0)

    def set_playhead(self, seconds: float, notify: bool = False) -> None:
        """Move the playhead programmatically (playback / stepping)."""
        value = self._clamp(seconds)
        if abs(value - self._playhead) < 1e-6:
            return
        self._playhead = value
        if notify:
            self.playheadMoved.emit(value)
        self.update()

    def add_segment(self, start: Optional[float] = None,
                    end: Optional[float] = None,
                    default_length: float = 5.0) -> int:
        """Add a segment and select it.  Defaults to *default_length* at the playhead."""
        if self._duration <= 0:
            return -1
        if start is None:
            start = self._playhead
        if end is None:
            end = min(start + default_length, self._duration)
            if end - start < MIN_SEGMENT_SEC:            # playhead sits at the end
                start = max(0.0, self._duration - default_length)
                end = self._duration
        seg = Segment(self._snap(start), self._snap(end), self._color_cursor)
        if seg.duration < MIN_SEGMENT_SEC:
            seg.end = self._clamp(seg.start + MIN_SEGMENT_SEC)
        self._color_cursor += 1
        self._segments.append(seg)
        self._select(len(self._segments) - 1)
        self.segmentsChanged.emit()
        self.update()
        return len(self._segments) - 1

    def remove_selected(self) -> bool:
        if not (0 <= self._selected < len(self._segments)):
            return False
        self._segments.pop(self._selected)
        self._select(min(self._selected, len(self._segments) - 1))
        self.segmentsChanged.emit()
        self.update()
        return True

    def clear_segments(self) -> None:
        if not self._segments:
            return
        self._segments.clear()
        self._color_cursor = 0
        self._select(-1)
        self.segmentsChanged.emit()
        self.update()

    def select(self, index: int) -> None:
        self._select(index)
        self.update()

    def set_selected_bounds(self, start: float, end: float) -> None:
        """Used by the sidebar's numeric in/out fields."""
        if not (0 <= self._selected < len(self._segments)):
            return
        seg = self._segments[self._selected]
        seg.start = self._snap(min(start, end))
        seg.end = self._snap(max(start, end))
        if seg.duration < MIN_SEGMENT_SEC:
            seg.end = self._clamp(seg.start + MIN_SEGMENT_SEC)
        self.segmentsChanged.emit()
        self.update()

    # ------------------------------------------------------------------ #
    # Coordinate helpers
    # ------------------------------------------------------------------ #

    def _track_rect(self) -> QRectF:
        return QRectF(PAD_X, PAD_TOP + RULER_H + TRACK_GAP,
                      max(1.0, self.width() - 2 * PAD_X), TRACK_H)

    def _x_for(self, seconds: float) -> float:
        track = self._track_rect()
        if self._duration <= 0:
            return track.left()
        ratio = max(0.0, min(1.0, seconds / self._duration))
        return track.left() + ratio * track.width()

    def _time_for(self, x: float) -> float:
        track = self._track_rect()
        if self._duration <= 0 or track.width() <= 0:
            return 0.0
        ratio = (x - track.left()) / track.width()
        return self._clamp(ratio * self._duration)

    def _clamp(self, seconds: float) -> float:
        return max(0.0, min(self._duration, float(seconds)))

    def _snap(self, seconds: float) -> float:
        """Quantise to the nearest frame boundary."""
        value = self._clamp(seconds)
        if self._fps <= 0:
            return value
        return self._clamp(round(value * self._fps) / self._fps)

    def _seg_rect(self, seg: Segment) -> QRectF:
        track = self._track_rect()
        left = self._x_for(seg.start)
        right = self._x_for(seg.end)
        return QRectF(left, track.top(), max(2.0, right - left), track.height())

    def _pixels_to_seconds(self, pixels: float) -> float:
        track = self._track_rect()
        if track.width() <= 0 or self._duration <= 0:
            return 0.0
        return pixels / track.width() * self._duration

    def _magnet(self, seconds: float, ignore_index: int) -> float:
        """Snap *seconds* to the playhead or a neighbouring edge when close."""
        tolerance = self._pixels_to_seconds(MAGNET_PX)
        if tolerance <= 0:
            return seconds
        candidates = [0.0, self._duration, self._playhead]
        for index, seg in enumerate(self._segments):
            if index == ignore_index:
                continue
            candidates.extend((seg.start, seg.end))
        best = min(candidates, key=lambda c: abs(c - seconds))
        return best if abs(best - seconds) <= tolerance else seconds

    # ------------------------------------------------------------------ #
    # Hit testing
    # ------------------------------------------------------------------ #

    def _hit_test(self, pos: QPointF) -> Tuple[int, int]:
        """Return ``(mode, segment_index)`` for a point; ``(_SCRUB, -1)`` if none."""
        track = self._track_rect()
        if not (track.top() - 4 <= pos.y() <= track.bottom() + 4):
            return (_SCRUB, -1)

        order = list(range(len(self._segments)))
        if 0 <= self._selected < len(self._segments):
            order.remove(self._selected)
            order.append(self._selected)           # selected segment wins ties

        for index in reversed(order):
            rect = self._seg_rect(self._segments[index])
            if pos.x() < rect.left() - GRAB_PX or pos.x() > rect.right() + GRAB_PX:
                continue
            if abs(pos.x() - rect.left()) <= GRAB_PX:
                return (_TRIM_L, index)
            if abs(pos.x() - rect.right()) <= GRAB_PX:
                return (_TRIM_R, index)
            if rect.left() <= pos.x() <= rect.right():
                return (_MOVE, index)
        return (_SCRUB, -1)

    def _select(self, index: int) -> None:
        index = index if 0 <= index < len(self._segments) else -1
        if index != self._selected:
            self._selected = index
            self.selectionChanged.emit(index)

    # ------------------------------------------------------------------ #
    # Events
    # ------------------------------------------------------------------ #

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._duration <= 0:
            return
        pos = event.position()
        mode, index = self._hit_test(pos)
        self._drag = mode
        self._drag_index = index

        if mode == _SCRUB:
            self._select(-1)
            self.set_playhead(self._snap(self._time_for(pos.x())), notify=True)
        else:
            self._select(index)
            if mode == _MOVE:
                self._grab_offset = self._time_for(pos.x()) - self._segments[index].start
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.update()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if self._duration <= 0:
            return

        if self._drag == _NONE:
            mode, index = self._hit_test(pos)
            self._hover_index = index
            if mode in (_TRIM_L, _TRIM_R):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif mode == _MOVE:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
            return

        raw = self._time_for(pos.x())

        if self._drag == _SCRUB:
            self.set_playhead(self._snap(raw), notify=True)
            return

        if not (0 <= self._drag_index < len(self._segments)):
            return
        seg = self._segments[self._drag_index]

        if self._drag == _TRIM_L:
            value = self._snap(self._magnet(raw, self._drag_index))
            seg.start = min(value, seg.end - MIN_SEGMENT_SEC)
            seg.start = max(0.0, seg.start)
        elif self._drag == _TRIM_R:
            value = self._snap(self._magnet(raw, self._drag_index))
            seg.end = max(value, seg.start + MIN_SEGMENT_SEC)
            seg.end = min(self._duration, seg.end)
        elif self._drag == _MOVE:
            length = seg.duration
            new_start = self._magnet(raw - self._grab_offset, self._drag_index)
            new_start = self._snap(max(0.0, min(self._duration - length, new_start)))
            seg.start = new_start
            seg.end = self._clamp(new_start + length)

        self.segmentsChanged.emit()
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag == _MOVE:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self._drag in (_MOVE, _TRIM_L, _TRIM_R):
            self.segmentsChanged.emit()
        self._drag = _NONE
        self._drag_index = -1
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        """Double-click on empty track adds a segment there."""
        if self._duration <= 0:
            return
        mode, _ = self._hit_test(event.position())
        if mode == _SCRUB:
            start = self._time_for(event.position().x())
            self.add_segment(start, min(start + 5.0, self._duration))

    def leaveEvent(self, event) -> None:
        self._hover_index = -1
        self.update()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.remove_selected():
                return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------ #
    # Painting
    # ------------------------------------------------------------------ #

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        track = self._track_rect()
        self._paint_track(painter, track)

        if self._duration <= 0:
            self._paint_empty(painter, track)
            painter.end()
            return

        self._paint_ruler(painter, track)
        for index, seg in enumerate(self._segments):
            self._paint_segment(painter, seg, index)
        self._paint_playhead(painter, track)
        painter.end()

    def _paint_track(self, painter: QPainter, track: QRectF) -> None:
        path = QPainterPath()
        path.addRoundedRect(track, 8, 8)
        gradient = QLinearGradient(track.topLeft(), track.bottomLeft())
        gradient.setColorAt(0.0, QColor("#1b1f27"))
        gradient.setColorAt(1.0, QColor("#15181e"))
        painter.fillPath(path, QBrush(gradient))
        painter.setPen(QPen(qcolor("border_soft"), 1))
        painter.drawPath(path)

    def _paint_empty(self, painter: QPainter, track: QRectF) -> None:
        painter.setPen(QPen(qcolor("text_faint")))
        font = painter.font()
        font.setPointSizeF(max(8.0, font.pointSizeF()))
        painter.setFont(font)
        painter.drawText(track, Qt.AlignmentFlag.AlignCenter,
                         "Open a video to start marking segments")

    def _paint_ruler(self, painter: QPainter, track: QRectF) -> None:
        font = QFont(painter.font())
        font.setPointSizeF(8.0)
        painter.setFont(font)
        metrics = QFontMetrics(font)

        # Pick a tick step that leaves at least ~68px between labels.
        min_px = 68.0
        step = _TICK_STEPS[-1]
        for candidate in _TICK_STEPS:
            if self._x_for(candidate) - self._x_for(0.0) >= min_px:
                step = candidate
                break

        baseline = PAD_TOP + RULER_H
        tick = 0.0
        while tick <= self._duration + 1e-6:
            x = self._x_for(tick)
            painter.setPen(QPen(QColor("#333a47"), 1))
            painter.drawLine(QPointF(x, baseline - 5), QPointF(x, baseline))
            label = format_timecode(tick)
            width = metrics.horizontalAdvance(label)
            left = min(max(x - width / 2, PAD_X - 4), self.width() - PAD_X - width + 4)
            painter.setPen(QPen(qcolor("text_faint")))
            painter.drawText(QRectF(left, PAD_TOP - 3, width + 8, RULER_H - 4),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             label)
            tick += step

        # Trailing tick for the exact end of the clip.
        end_x = self._x_for(self._duration)
        painter.setPen(QPen(QColor("#333a47"), 1))
        painter.drawLine(QPointF(end_x, baseline - 5), QPointF(end_x, baseline))

    def _paint_segment(self, painter: QPainter, seg: Segment, index: int) -> None:
        rect = self._seg_rect(seg)
        base = segment_color(seg.color_index)
        selected = index == self._selected
        hovered = index == self._hover_index

        fill = QColor(base)
        fill.setAlpha(96 if selected else (72 if hovered else 52))
        path = QPainterPath()
        path.addRoundedRect(rect.adjusted(0, 3, 0, -3), 6, 6)
        painter.fillPath(path, QBrush(fill))

        border = QColor(base)
        border.setAlpha(255 if selected else 170)
        painter.setPen(QPen(border, 2 if selected else 1))
        painter.drawPath(path)

        # Grab handles.
        handle_rect = rect.adjusted(0, 3, 0, -3)
        for side in ("l", "r"):
            x = handle_rect.left() if side == "l" else handle_rect.right() - HANDLE_W
            bar = QRectF(x, handle_rect.top(), HANDLE_W, handle_rect.height())
            grip = QPainterPath()
            grip.addRoundedRect(bar, 3, 3)
            painter.fillPath(grip, QBrush(QColor(base).lighter(115 if selected else 100)))
            painter.setPen(QPen(QColor(0, 0, 0, 90), 1))
            painter.drawPath(grip)
            mid_y = bar.center().y()
            painter.setPen(QPen(QColor(10, 14, 20, 180), 1))
            for offset in (-3, 0, 3):
                painter.drawLine(QPointF(bar.center().x() - 1, mid_y + offset),
                                 QPointF(bar.center().x() + 1, mid_y + offset))

        # Labels, only when there is room for them.
        inner = rect.adjusted(HANDLE_W + 6, 5, -(HANDLE_W + 6), -5)
        if inner.width() > 46:
            font = QFont(painter.font())
            font.setPointSizeF(8.5)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QPen(qcolor("text") if selected else qcolor("text_dim")))
            painter.drawText(inner, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                             f"#{index + 1}")
            if inner.width() > 132:
                font.setBold(False)
                painter.setFont(font)
                painter.drawText(
                    inner,
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                    f"{format_timecode(seg.start, True)}  +{seg.duration:.2f}s")

    def _paint_playhead(self, painter: QPainter, track: QRectF) -> None:
        x = self._x_for(self._playhead)
        top = PAD_TOP + RULER_H - 8

        painter.setPen(QPen(QColor(COLORS["text"]), 1.6))
        painter.drawLine(QPointF(x, top + 6), QPointF(x, track.bottom() + 2))

        head = QPolygonF([QPointF(x - 6, top - 2), QPointF(x + 6, top - 2),
                          QPointF(x, top + 7)])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(COLORS["text"])))
        painter.drawPolygon(head)
        painter.setBrush(Qt.BrushStyle.NoBrush)
