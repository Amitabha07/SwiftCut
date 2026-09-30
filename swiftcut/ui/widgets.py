"""Reusable building blocks: collapsible cards, the video canvas, small helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, List, Optional

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy, QSlider,
                             QToolButton, QVBoxLayout, QWidget)

from ..core.ffmpeg_engine import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
from .styles import COLORS, qcolor


def urls_to_paths(mime, extensions: Optional[Iterable[str]] = None) -> List[Path]:
    """Extract local file paths from a drop event's mime data."""
    allowed = {e.lower() for e in extensions} if extensions else None
    paths: List[Path] = []
    if not mime.hasUrls():
        return paths
    for url in mime.urls():
        if not url.isLocalFile():
            continue
        path = Path(url.toLocalFile())
        if allowed is None or path.suffix.lower() in allowed:
            paths.append(path)
    return paths


class CollapsibleBox(QWidget):
    """A settings card with a clickable header that folds its body away."""

    toggled = pyqtSignal(bool)

    def __init__(self, title: str, parent: Optional[QWidget] = None,
                 expanded: bool = True) -> None:
        super().__init__(parent)

        self._button = QToolButton(self)
        self._button.setObjectName("CardHeader")
        self._button.setCheckable(True)
        self._button.setChecked(expanded)
        # Escape "&": these are plain captions, not menu entries, so an
        # ampersand must render literally instead of becoming a mnemonic
        # ("Compression & Quality" would otherwise show as "Compression_Quality").
        self._button.setText(title.replace("&", "&&"))
        self._button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._button.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self._button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._button.clicked.connect(self._on_clicked)

        self._body = QFrame(self)
        self._body.setObjectName("Card")
        self._body.setVisible(expanded)
        self._layout = QVBoxLayout(self._body)
        self._layout.setContentsMargins(12, 12, 12, 12)
        self._layout.setSpacing(9)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._button)
        outer.addWidget(self._body)

    # -- API --------------------------------------------------------------- #

    def body(self) -> QVBoxLayout:
        """Layout to add the card's contents to."""
        return self._layout

    def set_title(self, title: str) -> None:
        """Re-label the header (used when the UI language changes)."""
        self._button.setText(title.replace("&", "&&"))

    def title(self) -> str:
        return self._button.text().replace("&&", "&")

    def addWidget(self, widget: QWidget) -> None:
        self._layout.addWidget(widget)

    def addLayout(self, layout) -> None:
        self._layout.addLayout(layout)

    def set_expanded(self, expanded: bool) -> None:
        self._button.setChecked(expanded)
        self._on_clicked(expanded)

    def _on_clicked(self, checked: bool) -> None:
        self._body.setVisible(checked)
        self._button.setArrowType(
            Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow)
        self.toggled.emit(checked)


class SliderRow(QWidget):
    """A slider with a caption on the left and a live value tag on the right."""

    valueChanged = pyqtSignal(int)

    def __init__(self, caption: str, minimum: int, maximum: int, value: int,
                 suffix: str = "", parent: Optional[QWidget] = None,
                 formatter=None) -> None:
        super().__init__(parent)
        self._suffix = suffix
        self._formatter = formatter

        self.caption = QLabel(caption, self)
        self.caption.setObjectName("Hint")
        self.value_tag = QLabel(self)
        self.value_tag.setObjectName("ValueTag")
        self.value_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.value_tag.setMinimumWidth(56)

        self.slider = QSlider(Qt.Orientation.Horizontal, self)
        self.slider.setRange(minimum, maximum)
        self.slider.setValue(value)
        self.slider.valueChanged.connect(self._on_change)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.caption)
        head.addStretch(1)
        head.addWidget(self.value_tag)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(head)
        layout.addWidget(self.slider)

        self._refresh(value)

    def _on_change(self, value: int) -> None:
        self._refresh(value)
        self.valueChanged.emit(value)

    def _refresh(self, value: int) -> None:
        if self._formatter:
            self.value_tag.setText(self._formatter(value))
        else:
            self.value_tag.setText(f"{value}{self._suffix}")

    def value(self) -> int:
        return self.slider.value()

    def setValue(self, value: int) -> None:
        self.slider.setValue(value)
        # Refresh explicitly: callers often block the slider's signals while
        # setting it programmatically, which would otherwise leave the tag
        # showing the previous value.
        self._refresh(self.slider.value())

    def setRange(self, minimum: int, maximum: int) -> None:
        self.slider.setRange(minimum, maximum)
        self._refresh(self.slider.value())      # the value may have been clamped


class VideoCanvas(QWidget):
    """Displays decoded frames, letterboxed, and accepts dropped files."""

    filesDropped = pyqtSignal(list)   # list[Path]
    clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._image: Optional[QImage] = None
        self._placeholder = "Drop a video here"
        self._sub = "or use  Open Video  -  mp4, mov, mkv, avi, webm"
        self._drag_active = False

        self.setAcceptDrops(True)
        self.setMinimumSize(QSize(480, 270))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    # -- API --------------------------------------------------------------- #

    def set_image(self, image: Optional[QImage]) -> None:
        self._image = image
        self.update()

    def image(self) -> Optional[QImage]:
        return self._image

    def clear(self) -> None:
        self._image = None
        self.update()

    def set_placeholder(self, title: str, subtitle: str = "") -> None:
        self._placeholder = title
        self._sub = subtitle
        self.update()

    # -- drag and drop ------------------------------------------------------ #

    def dragEnterEvent(self, event) -> None:
        allowed = VIDEO_EXTENSIONS | IMAGE_EXTENSIONS
        if urls_to_paths(event.mimeData(), allowed):
            self._drag_active = True
            self.update()
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drag_active = False
        self.update()

    def dropEvent(self, event) -> None:
        self._drag_active = False
        paths = urls_to_paths(event.mimeData(), VIDEO_EXTENSIONS | IMAGE_EXTENSIONS)
        self.update()
        if paths:
            self.filesDropped.emit(paths)
            event.acceptProposedAction()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    # -- painting ----------------------------------------------------------- #

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 10, 10)
        painter.fillPath(path, QBrush(QColor("#0c0e12")))

        if self._image is not None and not self._image.isNull():
            target = self._fit_rect(rect)
            painter.setClipPath(path)
            painter.drawImage(target, self._image)
            painter.setClipping(False)
        else:
            self._paint_placeholder(painter, rect)

        pen = QPen(qcolor("accent") if self._drag_active else qcolor("border"),
                   2 if self._drag_active else 1)
        if self._drag_active:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawPath(path)
        painter.end()

    def _fit_rect(self, bounds: QRectF) -> QRectF:
        """Largest rect inside *bounds* with the image's aspect ratio."""
        assert self._image is not None
        iw, ih = self._image.width(), self._image.height()
        if iw <= 0 or ih <= 0:
            return bounds
        scale = min(bounds.width() / iw, bounds.height() / ih)
        width, height = iw * scale, ih * scale
        return QRectF(bounds.left() + (bounds.width() - width) / 2,
                      bounds.top() + (bounds.height() - height) / 2,
                      width, height)

    def _paint_placeholder(self, painter: QPainter, rect: QRectF) -> None:
        center = rect.center()

        # Simple film-frame glyph so the empty state is not just text.
        box = QRectF(center.x() - 34, center.y() - 56, 68, 46)
        painter.setPen(QPen(QColor(COLORS["border"]), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 6, 6)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(COLORS["border"])))
        for index in range(4):
            y = box.top() + 7 + index * 10
            painter.drawRoundedRect(QRectF(box.left() + 5, y, 7, 5), 1.5, 1.5)
            painter.drawRoundedRect(QRectF(box.right() - 12, y, 7, 5), 1.5, 1.5)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        font = QFont(painter.font())
        font.setPointSizeF(12.0)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QPen(qcolor("text_dim")))
        painter.drawText(QRectF(rect.left(), center.y() - 6, rect.width(), 22),
                         Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                         self._placeholder)

        if self._sub:
            font.setPointSizeF(9.5)
            font.setBold(False)
            painter.setFont(font)
            painter.setPen(QPen(qcolor("text_faint")))
            painter.drawText(QRectF(rect.left(), center.y() + 18, rect.width(), 20),
                             Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                             self._sub)


def separator() -> QFrame:
    """A thin horizontal rule for use inside cards."""
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFixedHeight(1)
    line.setStyleSheet(f"background-color: {COLORS['border']}; border: none;")
    return line


def section_label(text: str) -> QLabel:
    """An uppercase micro-heading used inside settings cards."""
    label = QLabel(text.upper())
    label.setObjectName("SubHeading")
    return label
