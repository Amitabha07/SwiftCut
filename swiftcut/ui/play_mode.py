"""Fullscreen Play Mode window (with audio) and its settings dialog.

Play Mode uses ``PyQt6.QtMultimedia`` (``QMediaPlayer`` + ``QAudioOutput`` +
``QGraphicsVideoItem``) for smooth audio/video watching, completely decoupled
from Edit Mode's silent frame-exact OpenCV reader.

Key behaviours:
* Opens directly into fullscreen; ``F`` or double-click toggles fullscreen and
  windowed; ``Esc`` exits Play Mode and returns the final timestamp to the
  editor.
* ``Left`` / ``Right`` jump backward/forward by the configured number of
  seconds.
* Configured speed shortcuts work strictly via **press-and-hold**: holding a
  key switches playback to that speed immediately and releasing restores the
  normal playback speed (and pauses again if the hold started while paused).
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import (QEvent, QPoint, QPointF, QRect, QRectF, QSizeF, Qt,
                          QTimer, QUrl, pyqtSignal)
from PyQt6.QtGui import QBrush, QColor, QCursor, QKeySequence, QPainter
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtMultimediaWidgets import QGraphicsVideoItem
from PyQt6.QtWidgets import (QDialog, QDoubleSpinBox, QFrame, QGraphicsScene,
                             QGraphicsView, QHBoxLayout, QInputDialog,
                             QKeySequenceEdit, QLabel, QMenu, QPushButton,
                             QScrollArea, QSizePolicy, QSlider, QStyle,
                             QStyleOptionSlider, QVBoxLayout, QWidget)

from ..core.ffmpeg_engine import format_timecode
from ..core.play_config import (DEFAULT_JUMP_SECONDS, DEFAULT_PLAY_SPEED,
                                DEFAULT_SPEED_SHORTCUTS, MAX_JUMP_SECONDS,
                                MAX_PLAY_SPEED, MIN_JUMP_SECONDS,
                                MIN_PLAY_SPEED, PLAY_SPEED_PRESETS,
                                HoldSpeedController, PlayConfig, SpeedShortcut,
                                clamp_play_speed, compute_jump_target,
                                format_seconds, format_speed, normalize_shortcut,
                                save_play_config, validate_shortcuts)
from .i18n import tr
from .styles import COLORS
from .widgets import separator

_CURSOR_HIDE_MS = 2000
_OSD_HIDE_MS = 950
_CLICK_DELAY_MS = 220
_HOT_ZONE_MARGIN = 16
_HOT_ZONE_SIDE_PAD = 24


class _ClickJumpSlider(QSlider):
    """Horizontal slider where clicking anywhere on the groove jumps straight there."""

    jumped = pyqtSignal(int)
    released = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _value_for_x(self, x: float) -> int:
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        groove = self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, opt,
            QStyle.SubControl.SC_SliderGroove, self)
        handle = self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, opt,
            QStyle.SubControl.SC_SliderHandle, self)
        span = max(1, groove.width() - handle.width())
        pos = max(0.0, min(float(span), x - groove.left() - handle.width() / 2.0))
        return QStyle.sliderValueFromPosition(
            self.minimum(), self.maximum(), int(round(pos)), span)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            value = self._value_for_x(event.position().x())
            self.setValue(value)
            self.setSliderDown(True)
            self.jumped.emit(value)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.isSliderDown():
            value = self._value_for_x(event.position().x())
            self.setValue(value)
            self.jumped.emit(value)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            value = self._value_for_x(event.position().x())
            self.setValue(value)
            self.setSliderDown(False)
            self.jumped.emit(value)
            self.released.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _VideoView(QGraphicsView):
    """Frameless black QGraphicsView hosting a QGraphicsVideoItem."""

    singleClicked = pyqtSignal()
    doubleClicked = pyqtSignal()
    mouseMoved = pyqtSignal()
    wheelDelta = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._video_item = QGraphicsVideoItem()
        self._video_item.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self._video_item.nativeSizeChanged.connect(self._fit_video)
        self._scene.addItem(self._video_item)

        self.setScene(self._scene)
        self.setBackgroundBrush(QBrush(QColor("#000000")))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(_CLICK_DELAY_MS)
        self._click_timer.timeout.connect(self.singleClicked.emit)

    @property
    def video_item(self) -> QGraphicsVideoItem:
        return self._video_item

    def _fit_video(self, _size: Optional[QSizeF] = None) -> None:
        vp = self.viewport().size()
        w = max(1, vp.width())
        h = max(1, vp.height())
        self._scene.setSceneRect(QRectF(0.0, 0.0, float(w), float(h)))
        self._video_item.setPos(QPointF(0.0, 0.0))
        self._video_item.setSize(QSizeF(float(w), float(h)))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_video()

    def mouseMoveEvent(self, event) -> None:
        self.mouseMoved.emit()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        self.mouseMoved.emit()
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.start()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.stop()
            self.doubleClicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta:
            self.wheelDelta.emit(1 if delta > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)


# --------------------------------------------------------------------------- #
# Play Mode Settings Dialog
# --------------------------------------------------------------------------- #


class PlaySettingsDialog(QDialog):
    """Configure arrow-key jump duration and press-and-hold speed shortcuts."""

    def __init__(self, config: PlayConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("play_dlg.title"))
        self.setModal(True)
        self.resize(500, 480)
        self.setMinimumSize(440, 380)

        self._initial = config.copy()
        self._result: Optional[PlayConfig] = None
        self._rows: List[Tuple[QWidget, QKeySequenceEdit, QDoubleSpinBox]] = []

        self._build_ui()
        self._load_values(self._initial)

    @property
    def result_config(self) -> Optional[PlayConfig]:
        return self._result

    # -- UI construction --------------------------------------------------- #

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Jump seconds section
        jump_heading = QLabel(tr("play_dlg.section_jump").upper())
        jump_heading.setObjectName("SubHeading")
        root.addWidget(jump_heading)

        jump_row = QHBoxLayout()
        jump_row.setSpacing(10)
        jump_label = QLabel(tr("play_dlg.jump_label"))
        self._jump_spin = QDoubleSpinBox()
        self._jump_spin.setRange(MIN_JUMP_SECONDS, MAX_JUMP_SECONDS)
        self._jump_spin.setSingleStep(1.0)
        self._jump_spin.setDecimals(1)
        self._jump_spin.setSuffix(" s")
        self._jump_spin.setFixedWidth(110)
        jump_row.addWidget(jump_label)
        jump_row.addStretch(1)
        jump_row.addWidget(self._jump_spin)
        root.addLayout(jump_row)

        jump_note = QLabel(tr("play_dlg.jump_note"))
        jump_note.setObjectName("Hint")
        jump_note.setWordWrap(True)
        root.addWidget(jump_note)

        root.addWidget(separator())

        # Hold-to-speed shortcuts section
        sc_heading = QLabel(tr("play_dlg.section_shortcuts").upper())
        sc_heading.setObjectName("SubHeading")
        root.addWidget(sc_heading)

        sc_note = QLabel(tr("play_dlg.shortcuts_note"))
        sc_note.setObjectName("Hint")
        sc_note.setWordWrap(True)
        root.addWidget(sc_note)

        # Column headers
        header = QHBoxLayout()
        header.setContentsMargins(6, 0, 44, 0)
        header.setSpacing(10)
        col_key = QLabel(tr("play_dlg.col_key"))
        col_key.setObjectName("Hint")
        col_speed = QLabel(tr("play_dlg.col_speed"))
        col_speed.setObjectName("Hint")
        col_speed.setFixedWidth(104)
        header.addWidget(col_key, 1)
        header.addWidget(col_speed)
        root.addLayout(header)

        # Scrollable row list
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setMinimumHeight(160)

        holder = QWidget()
        self._rows_layout = QVBoxLayout(holder)
        self._rows_layout.setContentsMargins(2, 2, 6, 2)
        self._rows_layout.setSpacing(6)
        self._rows_layout.addStretch(1)
        scroll.setWidget(holder)
        root.addWidget(scroll, 1)

        # Row action bar
        actions = QHBoxLayout()
        actions.setSpacing(8)
        btn_add = QPushButton(tr("play_dlg.add"))
        btn_add.clicked.connect(self._on_add_row)
        btn_reset = QPushButton(tr("play_dlg.reset"))
        btn_reset.clicked.connect(self._on_reset_defaults)
        actions.addWidget(btn_add)
        actions.addStretch(1)
        actions.addWidget(btn_reset)
        root.addLayout(actions)

        # Validation error label
        self._error_label = QLabel("")
        self._error_label.setWordWrap(True)
        self._error_label.setStyleSheet(f"color: {COLORS['danger']};")
        self._error_label.setVisible(False)
        root.addWidget(self._error_label)

        root.addWidget(separator())

        # Dialog footer
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        btn_cancel = QPushButton(tr("play_dlg.cancel"))
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton(tr("play_dlg.save"))
        btn_save.setObjectName("Primary")
        btn_save.clicked.connect(self._on_save)
        footer.addWidget(btn_cancel)
        footer.addWidget(btn_save)
        root.addLayout(footer)

    # -- Row management ---------------------------------------------------- #

    def _clear_rows(self) -> None:
        for row_widget, _edit, _spin in self._rows:
            self._rows_layout.removeWidget(row_widget)
            row_widget.deleteLater()
        self._rows.clear()

    def _load_values(self, config: PlayConfig) -> None:
        self._jump_spin.setValue(config.jump_seconds)
        self._clear_rows()
        for shortcut in config.speed_shortcuts:
            self._append_row(shortcut.key, shortcut.speed)
        self._error_label.setVisible(False)

    def _append_row(self, key_text: str = "", speed: float = 2.0) -> QKeySequenceEdit:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(8)

        key_edit = QKeySequenceEdit()
        key_edit.setMaximumSequenceLength(1)
        key_edit.setClearButtonEnabled(True)
        if key_text:
            key_edit.setKeySequence(QKeySequence(key_text))
        key_edit.keySequenceChanged.connect(lambda _s: self._error_label.setVisible(False))

        speed_spin = QDoubleSpinBox()
        speed_spin.setRange(MIN_PLAY_SPEED, MAX_PLAY_SPEED)
        speed_spin.setSingleStep(0.25)
        speed_spin.setDecimals(2)
        speed_spin.setSuffix("x")
        speed_spin.setFixedWidth(104)
        speed_spin.setValue(clamp_play_speed(speed))

        btn_remove = QPushButton("×")
        btn_remove.setObjectName("Danger")
        btn_remove.setFixedWidth(34)
        btn_remove.setToolTip(tr("play_dlg.remove_tip"))
        btn_remove.clicked.connect(lambda _=False, r=row: self._remove_row(r))

        layout.addWidget(key_edit, 1)
        layout.addWidget(speed_spin)
        layout.addWidget(btn_remove)

        # Insert before the trailing stretch.
        insert_at = max(0, self._rows_layout.count() - 1)
        self._rows_layout.insertWidget(insert_at, row)
        self._rows.append((row, key_edit, speed_spin))
        return key_edit

    def _remove_row(self, target: QWidget) -> None:
        for index, (row, _edit, _spin) in enumerate(self._rows):
            if row is target:
                self._rows.pop(index)
                self._rows_layout.removeWidget(row)
                row.deleteLater()
                break
        self._error_label.setVisible(False)

    def _on_add_row(self) -> None:
        used_speeds = {round(spin.value(), 2) for _r, _e, spin in self._rows}
        next_speed = next(
            (s for s in (1.5, 2.0, 2.5, 3.0, 4.0, 0.5, 1.25, 5.0) if s not in used_speeds),
            2.0,
        )
        edit = self._append_row("", next_speed)
        edit.setFocus()

    def _on_reset_defaults(self) -> None:
        defaults = PlayConfig(
            jump_seconds=DEFAULT_JUMP_SECONDS,
            speed_shortcuts=list(DEFAULT_SPEED_SHORTCUTS),
            volume=self._initial.volume,
        )
        self._load_values(defaults)

    def _on_save(self) -> None:
        raw: List[SpeedShortcut] = []
        for _row, edit, spin in self._rows:
            seq = edit.keySequence()
            key_str = normalize_shortcut(
                seq.toString(QKeySequence.SequenceFormat.PortableText))
            raw.append(SpeedShortcut(key_str, float(spin.value())))

        valid, errors = validate_shortcuts(raw)
        if errors:
            reason, detail = errors[0]
            msg_key = {
                "empty": "play_dlg.err_empty",
                "reserved": "play_dlg.err_reserved",
                "duplicate": "play_dlg.err_duplicate",
            }.get(reason, "play_dlg.err_duplicate")
            self._error_label.setText(tr(msg_key, detail=detail))
            self._error_label.setVisible(True)
            return

        self._result = PlayConfig(
            jump_seconds=float(self._jump_spin.value()),
            speed_shortcuts=valid,
            volume=self._initial.volume,
        )
        self.accept()


# --------------------------------------------------------------------------- #
# Fullscreen Play Mode Window
# --------------------------------------------------------------------------- #


class PlayModeWindow(QWidget):
    """Dedicated fullscreen-capable video player with audio and hold-speed keys."""

    closedAt = pyqtSignal(float)        # final playback position in seconds
    configChanged = pyqtSignal(object)  # updated PlayConfig
    playbackError = pyqtSignal(str)     # error detail for the main log

    def __init__(
        self,
        media_path: Path,
        start_seconds: float,
        duration_seconds: float,
        config: PlayConfig,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self._media_path = Path(media_path)
        self._config = config.copy()
        self._controller = HoldSpeedController(
            shortcuts=self._config.speed_shortcuts,
            base_speed=DEFAULT_PLAY_SPEED,
        )

        self._duration_ms = max(0, int(round(max(0.0, duration_seconds) * 1000.0)))
        self._last_pos_ms = max(0, int(round(max(0.0, start_seconds) * 1000.0)))
        if self._duration_ms > 0:
            if self._last_pos_ms >= max(0, self._duration_ms - 100):
                self._last_pos_ms = 0
            else:
                self._last_pos_ms = min(self._last_pos_ms, self._duration_ms)
        self._pending_seek_ms: Optional[int] = self._last_pos_ms
        self._closed_emitted = False
        self._dialog_open = False
        self._menu_open = False
        self._top_zone = QRect()
        self._bottom_zone = QRect()

        self.setWindowTitle(f"SwiftCut — {self._media_path.name}")
        self.setMinimumSize(640, 360)
        self.resize(1280, 720)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setStyleSheet("PlayModeWindow { background-color: #000000; }")

        # -- Media engine -------------------------------------------------- #
        self._audio = QAudioOutput(self)
        self._audio.setVolume(self._config.volume)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio)

        # -- Video surface ------------------------------------------------- #
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._view = _VideoView(self)
        layout.addWidget(self._view)
        self._player.setVideoOutput(self._view.video_item)

        self._view.singleClicked.connect(self.toggle_playback)
        self._view.doubleClicked.connect(self.toggle_fullscreen)
        self._view.mouseMoved.connect(self._on_pointer_moved)
        self._view.wheelDelta.connect(lambda step: self.adjust_volume(step * 0.05))

        # -- Floating overlays --------------------------------------------- #
        self._build_top_bar()
        self._build_bottom_bar()
        self._build_osd()

        # -- Timers -------------------------------------------------------- #
        self._cursor_timer = QTimer(self)
        self._cursor_timer.setSingleShot(True)
        self._cursor_timer.setInterval(_CURSOR_HIDE_MS)
        self._cursor_timer.timeout.connect(self._maybe_hide_cursor)

        self._osd_timer = QTimer(self)
        self._osd_timer.setSingleShot(True)
        self._osd_timer.setInterval(_OSD_HIDE_MS)
        self._osd_timer.timeout.connect(self._on_osd_timeout)

        # -- Player signals ------------------------------------------------ #
        self._player.durationChanged.connect(self._on_duration_changed)
        self._player.positionChanged.connect(self._on_position_changed)
        self._player.playbackStateChanged.connect(self._on_state_changed)
        self._player.mediaStatusChanged.connect(self._on_media_status_changed)
        self._player.seekableChanged.connect(self._on_seekable_changed)
        self._player.errorOccurred.connect(self._on_player_error)

        self.retranslate()
        self._sync_volume_controls()
        self._sync_speed_button()
        self._update_timecode(self._last_pos_ms)
        if self._duration_ms > 0:
            self._seek_slider.setRange(0, self._duration_ms)
            self._seek_slider.setValue(self._last_pos_ms)

        # Load source and start playback.
        self._player.setSource(QUrl.fromLocalFile(str(self._media_path)))
        self._player.setPlaybackRate(self._controller.effective_speed)

    # -- Public API -------------------------------------------------------- #

    def start_fullscreen(self) -> None:
        """Show the window directly in fullscreen and begin playback."""
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self._layout_overlays()
        self._update_fullscreen_button()
        self._player.play()
        self._sync_hud_visibility()

    def current_position_seconds(self) -> float:
        """Latest playback position in seconds (used to sync Edit Mode)."""
        if self._pending_seek_ms is not None:
            return self._pending_seek_ms / 1000.0
        return self._last_pos_ms / 1000.0

    def apply_config(self, config: PlayConfig) -> None:
        """Apply updated jump/shortcut settings live."""
        self._release_all_holds()
        self._config = config.copy()
        self._controller.set_shortcuts(self._config.speed_shortcuts)
        self._refresh_config_labels()

    def retranslate(self) -> None:
        """Re-apply all localized text in the current UI language."""
        self._badge_label.setText(tr("play.badge"))
        self._btn_settings.setText(tr("play.settings"))
        self._btn_settings.setToolTip(tr("play.tip_settings"))
        self._btn_exit.setText(tr("play.exit"))
        self._btn_exit.setToolTip(tr("play.tip_exit"))
        self._btn_fullscreen.setToolTip(tr("play.tip_fullscreen"))
        self._btn_speed.setToolTip(tr("play.tip_speed"))
        self._btn_mute.setToolTip(tr("play.tip_mute"))
        self._update_fullscreen_button()
        self._update_play_button()
        self._sync_volume_controls()
        self._refresh_config_labels()

    # -- Overlay construction ---------------------------------------------- #

    def _build_top_bar(self) -> None:
        self._top_bar = QFrame(self)
        self._top_bar.setMouseTracking(True)
        self._top_bar.setVisible(False)
        self._top_bar.setStyleSheet(
            "QFrame {"
            "  background-color: rgba(18, 20, 25, 215);"
            "  border-bottom: 1px solid rgba(47, 53, 65, 190);"
            "}"
            "QLabel { background: transparent; border: none; }"
        )

        row = QHBoxLayout(self._top_bar)
        row.setContentsMargins(18, 10, 18, 10)
        row.setSpacing(10)

        self._badge_label = QLabel()
        self._badge_label.setStyleSheet(
            f"background-color: {COLORS['accent_soft']};"
            f"color: {COLORS['accent']};"
            "border-radius: 5px; padding: 3px 9px;"
            "font-size: 11px; font-weight: 700; letter-spacing: 0.8px;"
        )

        self._title_label = QLabel(self._media_path.name)
        self._title_label.setObjectName("Heading")
        self._title_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        self._btn_settings = QPushButton()
        self._btn_settings.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_settings.clicked.connect(self.open_settings_dialog)

        self._btn_fullscreen = QPushButton()
        self._btn_fullscreen.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_fullscreen.clicked.connect(self.toggle_fullscreen)

        self._btn_exit = QPushButton()
        self._btn_exit.setObjectName("Danger")
        self._btn_exit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_exit.clicked.connect(self.close)

        row.addWidget(self._badge_label)
        row.addWidget(self._title_label, 1)
        row.addWidget(self._btn_settings)
        row.addWidget(self._btn_fullscreen)
        row.addWidget(self._btn_exit)

    def _build_bottom_bar(self) -> None:
        self._bottom_bar = QFrame(self)
        self._bottom_bar.setMouseTracking(True)
        self._bottom_bar.setVisible(False)
        self._bottom_bar.setStyleSheet(
            "QFrame {"
            "  background-color: rgba(18, 20, 25, 224);"
            "  border: 1px solid rgba(47, 53, 65, 210);"
            "  border-radius: 12px;"
            "}"
            "QLabel { background: transparent; border: none; }"
        )

        col = QVBoxLayout(self._bottom_bar)
        col.setContentsMargins(16, 10, 16, 10)
        col.setSpacing(8)

        # Seek slider
        self._seek_slider = _ClickJumpSlider(self._bottom_bar)
        self._seek_slider.setRange(0, 0)
        self._seek_slider.jumped.connect(self._on_seek_slider)
        self._seek_slider.released.connect(self._sync_hud_visibility)
        col.addWidget(self._seek_slider)

        # Transport + speed + volume row
        controls = QHBoxLayout()
        controls.setSpacing(8)

        self._btn_play = QPushButton()
        self._btn_play.setObjectName("Primary")
        self._btn_play.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_play.setMinimumWidth(82)
        self._btn_play.clicked.connect(self.toggle_playback)

        self._btn_back = QPushButton()
        self._btn_back.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_back.clicked.connect(
            lambda: self.jump_by(-self._config.jump_seconds))

        self._btn_forward = QPushButton()
        self._btn_forward.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_forward.clicked.connect(
            lambda: self.jump_by(+self._config.jump_seconds))

        self._timecode = QLabel("00:00:00 / 00:00:00")
        self._timecode.setObjectName("Timecode")

        self._btn_speed = QPushButton("1x ▾")
        self._btn_speed.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_speed.setMinimumWidth(78)
        self._btn_speed.clicked.connect(self._show_speed_menu)

        self._btn_mute = QPushButton()
        self._btn_mute.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_mute.setMinimumWidth(56)
        self._btn_mute.clicked.connect(self.toggle_mute)

        self._volume_slider = _ClickJumpSlider(self._bottom_bar)
        self._volume_slider.setRange(0, 100)
        self._volume_slider.setFixedWidth(100)
        self._volume_slider.jumped.connect(self._on_volume_slider)
        self._volume_slider.released.connect(self._sync_hud_visibility)

        controls.addWidget(self._btn_play)
        controls.addWidget(self._btn_back)
        controls.addWidget(self._btn_forward)
        controls.addSpacing(4)
        controls.addWidget(self._timecode)
        controls.addStretch(1)
        controls.addWidget(self._btn_speed)
        controls.addWidget(self._btn_mute)
        controls.addWidget(self._volume_slider)
        col.addLayout(controls)

        # Compact shortcut reference strip
        self._hint_label = QLabel("")
        self._hint_label.setObjectName("Hint")
        self._hint_label.setStyleSheet(
            f"color: {COLORS['text_faint']}; font-size: 11px; "
            "background: transparent; border: none;"
        )
        col.addWidget(self._hint_label)

    def _build_osd(self) -> None:
        self._osd = QLabel("", self)
        self._osd.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._osd.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._osd.setVisible(False)
        self._style_osd(accent=False)

    def _style_osd(self, accent: bool) -> None:
        if accent:
            self._osd.setStyleSheet(
                f"background-color: rgba(29, 52, 80, 232);"
                f"color: {COLORS['accent_lite']};"
                f"border: 1px solid {COLORS['accent']};"
                "border-radius: 10px; padding: 8px 18px;"
                "font-size: 16px; font-weight: 700;"
            )
        else:
            self._osd.setStyleSheet(
                "background-color: rgba(18, 20, 25, 220);"
                f"color: {COLORS['text']};"
                f"border: 1px solid {COLORS['border']};"
                "border-radius: 10px; padding: 8px 18px;"
                "font-size: 15px; font-weight: 600;"
            )

    def _layout_overlays(self) -> None:
        w = self.width()
        h = self.height()

        top_h = self._top_bar.sizeHint().height()
        self._top_bar.setGeometry(0, 0, w, top_h)
        self._top_zone = QRect(0, 0, w, top_h + _HOT_ZONE_MARGIN)

        margin_x = min(36, max(12, w // 30))
        bar_w = max(320, min(w - 2 * margin_x, 1120))
        bar_h = self._bottom_bar.sizeHint().height()
        bar_x = (w - bar_w) // 2
        bar_y = max(top_h + 8, h - bar_h - 18)
        self._bottom_bar.setGeometry(bar_x, bar_y, bar_w, bar_h)

        zone_x = max(0, bar_x - _HOT_ZONE_SIDE_PAD)
        zone_right = min(w, bar_x + bar_w + _HOT_ZONE_SIDE_PAD)
        zone_y = max(0, bar_y - _HOT_ZONE_MARGIN)
        self._bottom_zone = QRect(
            zone_x, zone_y, max(0, zone_right - zone_x), max(0, h - zone_y))

        self._position_osd()
        self._top_bar.raise_()
        self._bottom_bar.raise_()
        self._osd.raise_()

    def _position_osd(self) -> None:
        self._osd.adjustSize()
        ow = self._osd.width()
        oh = self._osd.height()
        top_offset = max(68, self._top_bar.sizeHint().height() + 20)
        self._osd.setGeometry((self.width() - ow) // 2, top_offset, ow, oh)

    # -- HUD & OSD helpers ------------------------------------------------- #

    def _restore_cursor(self) -> None:
        self.unsetCursor()
        self._view.viewport().unsetCursor()

    def _sync_hud_visibility(
        self,
        pointer_pos: Optional[QPoint] = None,
        *,
        pointer_inside: Optional[bool] = None,
    ) -> None:
        """Always hide bars unless the pointer is in that bar's area."""
        pos = self.mapFromGlobal(QCursor.pos()) if pointer_pos is None else pointer_pos
        inside = self.rect().contains(pos) if pointer_inside is None else pointer_inside

        slider_dragging = (self._seek_slider.isSliderDown()
                           or self._volume_slider.isSliderDown())
        show_top = inside and self._top_zone.contains(pos)
        show_bottom = (
            (inside and self._bottom_zone.contains(pos))
            or self._menu_open
            or slider_dragging
        )

        self._top_bar.setVisible(show_top)
        self._bottom_bar.setVisible(show_bottom)

        if (show_top or show_bottom or not self._is_playing()
                or self._dialog_open or self._menu_open or not self.isFullScreen()):
            self._cursor_timer.stop()
            self._restore_cursor()
        else:
            self._cursor_timer.start()

    def _maybe_hide_cursor(self) -> None:
        if (not self._is_playing() or self._dialog_open or self._menu_open
                or not self.isFullScreen()
                or self._top_bar.isVisible() or self._bottom_bar.isVisible()):
            return
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._view.viewport().setCursor(Qt.CursorShape.BlankCursor)

    def _on_pointer_moved(self) -> None:
        self._restore_cursor()
        self._sync_hud_visibility()

    def _show_osd(self, text: str, *, persistent: bool = False,
                  accent: bool = False) -> None:
        self._style_osd(accent=accent)
        self._osd.setText(text)
        self._position_osd()
        self._osd.setVisible(True)
        self._osd.raise_()
        if persistent:
            self._osd_timer.stop()
        else:
            self._osd_timer.start()

    def _on_osd_timeout(self) -> None:
        if self._controller.is_holding:
            self._show_hold_osd()
        else:
            self._osd.setVisible(False)

    def _show_hold_osd(self) -> None:
        self._show_osd(
            tr("play.osd_hold",
               speed=format_speed(self._controller.effective_speed),
               shortcut=self._controller.active_shortcut_label),
            persistent=True,
            accent=True,
        )

    # -- Playback controls ------------------------------------------------- #

    def _is_playing(self) -> bool:
        return self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def toggle_playback(self) -> None:
        self._controller.clear_hold_started_playback()
        if self._is_playing():
            self._player.pause()
            self._show_osd(tr("play.osd_paused"))
        else:
            if (self._player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia
                    or (self._duration_ms > 0
                        and self._last_pos_ms >= self._duration_ms - 100)):
                self._player.setPosition(0)
                self._last_pos_ms = 0
            self._player.setPlaybackRate(self._controller.effective_speed)
            self._player.play()
            self._show_osd(tr("play.osd_playing"))
        self._sync_hud_visibility()

    def jump_by(self, delta_seconds: float) -> None:
        current = (self._pending_seek_ms if self._pending_seek_ms is not None
                   else self._last_pos_ms)
        duration = self._player.duration() or self._duration_ms
        target = compute_jump_target(current, delta_seconds, duration)
        self._last_pos_ms = target
        if self._player.isSeekable():
            self._pending_seek_ms = None
            self._player.setPosition(target)
        else:
            self._pending_seek_ms = target
        if not self._seek_slider.isSliderDown():
            self._seek_slider.setValue(target)
        self._update_timecode(target)

        sign = "+" if delta_seconds >= 0 else "-"
        self._show_osd(f"{sign}{format_seconds(abs(delta_seconds))}")

    def set_base_speed(self, speed: float) -> None:
        effective = self._controller.set_base_speed(speed)
        self._player.setPlaybackRate(effective)
        self._sync_speed_button()
        if not self._controller.is_holding:
            self._show_osd(tr("play.osd_speed", speed=format_speed(effective)))

    def adjust_volume(self, delta: float) -> None:
        new_vol = max(0.0, min(1.0, self._audio.volume() + delta))
        if self._audio.isMuted() and delta > 0:
            self._audio.setMuted(False)
        self._audio.setVolume(new_vol)
        self._config.volume = new_vol
        save_play_config(self._config)
        self.configChanged.emit(self._config.copy())
        self._sync_volume_controls()
        self._show_osd(tr("play.osd_volume", percent=int(round(new_vol * 100))))

    def toggle_mute(self) -> None:
        muted = not self._audio.isMuted()
        self._audio.setMuted(muted)
        self._sync_volume_controls()
        if muted:
            self._show_osd(tr("play.osd_muted"))
        else:
            self._show_osd(
                tr("play.osd_volume", percent=int(round(self._audio.volume() * 100))))

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
            self._restore_cursor()
        else:
            self.showFullScreen()
        self._update_fullscreen_button()
        self._layout_overlays()
        self._sync_hud_visibility()
        self.setFocus()

    def _show_speed_menu(self) -> None:
        menu = QMenu(self)
        current = self._controller.base_speed
        for preset in PLAY_SPEED_PRESETS:
            action = menu.addAction(format_speed(preset))
            action.setCheckable(True)
            action.setChecked(abs(preset - current) < 1e-4)
            action.triggered.connect(lambda _=False, s=preset: self.set_base_speed(s))
        menu.addSeparator()
        custom = menu.addAction(tr("play.speed_custom"))
        custom.triggered.connect(self._prompt_custom_speed)

        self._menu_open = True
        self._sync_hud_visibility()
        try:
            pos = self._btn_speed.mapToGlobal(self._btn_speed.rect().topLeft())
            menu.exec(pos - self._menu_offset(menu))
        finally:
            self._menu_open = False
            self.setFocus()
            self._sync_hud_visibility()

    @staticmethod
    def _menu_offset(menu: QMenu) -> QPoint:
        return QPoint(0, menu.sizeHint().height() + 4)

    def _prompt_custom_speed(self) -> None:
        self._release_all_holds()
        self._dialog_open = True
        self._sync_hud_visibility()
        try:
            value, ok = QInputDialog.getDouble(
                self,
                tr("play.custom_speed_title"),
                tr("play.custom_speed_label",
                   min=f"{MIN_PLAY_SPEED:g}", max=f"{MAX_PLAY_SPEED:g}"),
                self._controller.base_speed,
                MIN_PLAY_SPEED,
                MAX_PLAY_SPEED,
                2,
            )
            if ok:
                self.set_base_speed(clamp_play_speed(value))
        finally:
            self._dialog_open = False
            self.setFocus()
            self._sync_hud_visibility()

    def open_settings_dialog(self) -> None:
        self._release_all_holds()
        was_playing = self._is_playing()
        if was_playing:
            self._player.pause()
        self._dialog_open = True
        self._sync_hud_visibility()
        try:
            dialog = PlaySettingsDialog(self._config, self)
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_config:
                self._config = dialog.result_config
                save_play_config(self._config)
                self._controller.set_shortcuts(self._config.speed_shortcuts)
                self._refresh_config_labels()
                self.configChanged.emit(self._config.copy())
        finally:
            self._dialog_open = False
            if was_playing:
                self._player.setPlaybackRate(self._controller.effective_speed)
                self._player.play()
            self.setFocus()
            self._sync_hud_visibility()

    # -- UI sync helpers --------------------------------------------------- #

    def _update_fullscreen_button(self) -> None:
        self._btn_fullscreen.setText(
            tr("play.windowed") if self.isFullScreen() else tr("play.fullscreen"))

    def _update_play_button(self) -> None:
        self._btn_play.setText(
            tr("btn.pause") if self._is_playing() else tr("btn.play"))

    def _sync_speed_button(self) -> None:
        eff = self._controller.effective_speed
        self._btn_speed.setText(f"{format_speed(eff)} ▾")
        if self._controller.is_holding:
            self._btn_speed.setStyleSheet(
                f"background-color: {COLORS['accent_soft']};"
                f"border-color: {COLORS['accent']};"
                f"color: {COLORS['accent_lite']}; font-weight: 700;"
            )
        else:
            self._btn_speed.setStyleSheet("")

    def _sync_volume_controls(self) -> None:
        muted = self._audio.isMuted()
        percent = int(round(self._audio.volume() * 100))
        self._btn_mute.setText(
            tr("play.vol_mute") if muted or percent == 0 else f"{percent}%")
        blocked = self._volume_slider.blockSignals(True)
        self._volume_slider.setValue(0 if muted else percent)
        self._volume_slider.blockSignals(blocked)

    def _refresh_config_labels(self) -> None:
        step = format_seconds(self._config.jump_seconds)
        self._btn_back.setText(f"-{step}")
        self._btn_forward.setText(f"+{step}")
        self._btn_back.setToolTip(tr("play.tip_jump_back", seconds=step))
        self._btn_forward.setToolTip(tr("play.tip_jump_forward", seconds=step))

        jump_hint = tr("play.hint_jump", seconds=step)
        if self._config.speed_shortcuts:
            pairs = " · ".join(
                f"{s.key} ({format_speed(s.speed)})"
                for s in self._config.speed_shortcuts
            )
            hold_hint = tr("play.hint_hold", bindings=pairs)
        else:
            hold_hint = tr("play.hint_no_shortcuts")
        self._hint_label.setText(f"{jump_hint}   |   {hold_hint}")
        self._layout_overlays()

    def _update_timecode(self, pos_ms: int) -> None:
        total_ms = self._player.duration() or self._duration_ms
        self._timecode.setText(
            f"{format_timecode(pos_ms / 1000.0)} / "
            f"{format_timecode(total_ms / 1000.0)}"
        )

    # -- Player signal slots ----------------------------------------------- #

    def _apply_pending_seek(self) -> None:
        if self._pending_seek_ms is None:
            return
        if not self._player.isSeekable():
            return
        target = self._pending_seek_ms
        if self._duration_ms > 0:
            target = min(target, self._duration_ms)
        self._pending_seek_ms = None
        self._last_pos_ms = target
        self._player.setPosition(target)
        self._player.setPlaybackRate(self._controller.effective_speed)

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        ):
            self._apply_pending_seek()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._release_all_holds()
            self._sync_hud_visibility()

    def _on_seekable_changed(self, seekable: bool) -> None:
        if seekable:
            self._apply_pending_seek()

    def _on_duration_changed(self, duration_ms: int) -> None:
        if duration_ms > 0:
            self._duration_ms = int(duration_ms)
            self._seek_slider.setRange(0, self._duration_ms)
            self._update_timecode(self._last_pos_ms)

    def _on_position_changed(self, position_ms: int) -> None:
        if self._pending_seek_ms is not None:
            return
        self._last_pos_ms = int(position_ms)
        if not self._seek_slider.isSliderDown():
            blocked = self._seek_slider.blockSignals(True)
            self._seek_slider.setValue(self._last_pos_ms)
            self._seek_slider.blockSignals(blocked)
        self._update_timecode(self._last_pos_ms)

    def _on_state_changed(self, _state: QMediaPlayer.PlaybackState) -> None:
        self._update_play_button()
        self._sync_hud_visibility()

    def _on_player_error(self, _error: QMediaPlayer.Error, message: str) -> None:
        detail = message or "Playback failed"
        self.playbackError.emit(detail)
        self._show_osd(detail)

    def _on_seek_slider(self, value_ms: int) -> None:
        self._last_pos_ms = int(value_ms)
        if self._player.isSeekable():
            self._pending_seek_ms = None
            self._player.setPosition(self._last_pos_ms)
        else:
            self._pending_seek_ms = self._last_pos_ms
        self._update_timecode(self._last_pos_ms)
        self._sync_hud_visibility()

    def _on_volume_slider(self, percent: int) -> None:
        vol = max(0.0, min(1.0, percent / 100.0))
        self._audio.setMuted(vol == 0.0)
        self._audio.setVolume(vol)
        self._config.volume = vol
        save_play_config(self._config)
        self.configChanged.emit(self._config.copy())
        self._sync_volume_controls()
        self._sync_hud_visibility()

    # -- Hold-speed release safety ----------------------------------------- #

    def _release_all_holds(self) -> None:
        was_holding, base_speed, should_pause = self._controller.release_all()
        if not was_holding:
            return
        self._player.setPlaybackRate(base_speed)
        if should_pause and self._is_playing():
            self._player.pause()
        self._sync_speed_button()
        self._osd.setVisible(False)

    # -- Qt events --------------------------------------------------------- #

    def keyPressEvent(self, event) -> None:
        matched, new_speed, should_play = self._controller.handle_key_press(
            event.key(),
            event.modifiers(),
            is_auto_repeat=event.isAutoRepeat(),
            scan_code=event.nativeScanCode(),
            was_playing=self._is_playing(),
        )
        if matched:
            if new_speed is not None:
                self._player.setPlaybackRate(new_speed)
            if should_play:
                if (self._player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia
                        or (self._duration_ms > 0
                            and self._last_pos_ms >= self._duration_ms - 100)):
                    self._player.setPosition(0)
                    self._last_pos_ms = 0
                self._player.setPlaybackRate(self._controller.effective_speed)
                self._player.play()
            if self._controller.is_holding:
                self._sync_speed_button()
                self._show_hold_osd()
            event.accept()
            return

        key = event.key()
        mods = event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.ShiftModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        )
        if key == Qt.Key.Key_Escape:
            if not event.isAutoRepeat():
                self.close()
            event.accept()
            return
        if mods == Qt.KeyboardModifier.NoModifier:
            if key == Qt.Key.Key_F:
                if not event.isAutoRepeat():
                    self.toggle_fullscreen()
                event.accept()
                return
            if key == Qt.Key.Key_Space:
                if not event.isAutoRepeat():
                    self.toggle_playback()
                event.accept()
                return
            if key == Qt.Key.Key_Left:
                self.jump_by(-self._config.jump_seconds)
                event.accept()
                return
            if key == Qt.Key.Key_Right:
                self.jump_by(+self._config.jump_seconds)
                event.accept()
                return
            if key == Qt.Key.Key_Up:
                self.adjust_volume(+0.05)
                event.accept()
                return
            if key == Qt.Key.Key_Down:
                self.adjust_volume(-0.05)
                event.accept()
                return
            if key == Qt.Key.Key_M:
                if not event.isAutoRepeat():
                    self.toggle_mute()
                event.accept()
                return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        matched, new_speed, should_pause = self._controller.handle_key_release(
            event.key(),
            event.modifiers(),
            is_auto_repeat=event.isAutoRepeat(),
            scan_code=event.nativeScanCode(),
        )
        if matched:
            if new_speed is not None:
                self._player.setPlaybackRate(new_speed)
            if should_pause and self._is_playing():
                self._player.pause()
            self._sync_speed_button()
            if self._controller.is_holding:
                self._show_hold_osd()
            else:
                self._osd_timer.stop()
                self._osd.setVisible(False)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self._on_pointer_moved()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._sync_hud_visibility(pointer_inside=False)
        super().leaveEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_overlays()
        self._sync_hud_visibility()

    def focusOutEvent(self, event) -> None:
        self._release_all_holds()
        super().focusOutEvent(event)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowDeactivate:
            self._release_all_holds()
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        self._release_all_holds()
        self._cursor_timer.stop()
        self._osd_timer.stop()
        final_seconds = self.current_position_seconds()
        self._player.stop()
        # Release the file handle immediately so FFmpeg/editor are never blocked.
        self._player.setSource(QUrl())
        if not self._closed_emitted:
            self._closed_emitted = True
            self.closedAt.emit(final_seconds)
        event.accept()
