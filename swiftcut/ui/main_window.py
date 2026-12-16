"""SwiftCut main window: three-zone workspace assembly and all wiring.

Every user-visible string goes through :func:`swiftcut.ui.i18n.tr`. Widgets are
registered as they are built (see :meth:`MainWindow._t`), so switching language
re-applies the whole UI in place - no restart, no rebuilt layout.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSlot
from PyQt6.QtGui import (QAction, QActionGroup, QDesktopServices, QImage,
                         QKeySequence, QShortcut)
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox,
                             QDialog, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMainWindow, QMessageBox,
                             QPlainTextEdit, QProgressBar, QPushButton,
                             QRadioButton, QScrollArea, QSizePolicy, QSpinBox,
                             QSplitter, QTabWidget, QVBoxLayout, QWidget)

from ..core.ffmpeg_engine import (AUDIO_MODES, ENCODER_PROFILES, IMAGE_EXTENSIONS,
                                  RESOLUTION_PRESETS, SPEED_PRESETS,
                                  VIDEO_EXTENSIONS, EncoderProfile, ExportSettings,
                                  FFmpegNotFoundError, FFmpegWorker, ImageBatchWorker,
                                  ImageSettings, MediaInfo, audio_codec_for,
                                  available_encoders, build_export_plan,
                                  encoder_profile, find_ffmpeg, find_ffprobe,
                                  ffmpeg_version, pick_video_encoder,
                                  format_frame_stamp, format_size, format_timecode,
                                  probe_media, sanitize_stem)
from ..core.frame_reader import DecoderThread
from ..core.play_config import PlayConfig, load_play_config, save_play_config
from .i18n import (LANGUAGES, current_language, language_name, set_language, tr)
from .play_mode import PlayModeWindow, PlaySettingsDialog
from .styles import COLORS
from .timeline import TimelineWidget
from .widgets import CollapsibleBox, SliderRow, VideoCanvas, section_label, separator

APP_NAME = "SwiftCut"
SIDEBAR_WIDTH = 384

#: Bounds of the speed multiplier, shared by the slider, the spin box and the
#: preview. Both the preview and the export honour whatever is set here.
MIN_SPEED = 0.1
MAX_SPEED = 20.0

#: ``(translation key, engine value)`` - the engine value never gets translated,
#: so the combo can be relabelled without touching what the exporter receives.
AUDIO_MODE_ITEMS = [
    ("audio.resample", "resample"),
    ("audio.mute", "mute"),
    ("audio.pitch", "drop_pitch"),
]

QUALITY_PRESET_ITEMS = [
    ("quality.web_fast", "Web Fast"),
    ("quality.balanced", "Balanced"),
    ("quality.archival", "Archival Quality"),
    ("quality.custom", "Custom"),
]

QUALITY_NOTE_KEYS = {
    "Web Fast": "quality.web_fast.note",
    "Balanced": "quality.balanced.note",
    "Archival Quality": "quality.archival.note",
    "Custom": "quality.custom.note",
}

#: One-line guidance shown under the codec picker, per encoder.
CODEC_NOTE_KEYS = {
    "libx264": "codec.h264.note",
    "libx265": "codec.h265.note",
    "libsvtav1": "codec.av1_svt.note",
    "libaom-av1": "codec.av1_aom.note",
    "libvpx-vp9": "codec.vp9.note",
    "mpeg4": "codec.mpeg4.note",
}

IMAGE_FORMAT_ITEMS = [
    ("img.keep_original", "Keep original"),
    ("", "WebP"),
    ("", "JPEG"),
    ("", "PNG"),
]


class MainWindow(QMainWindow):
    """The application window."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1440, 900)
        self.setMinimumSize(1080, 700)
        self.setAcceptDrops(True)

        # -- state --------------------------------------------------------- #
        self.media: Optional[MediaInfo] = None
        self.decoder: Optional[DecoderThread] = None
        self.worker = None                      # FFmpegWorker | ImageBatchWorker
        self.frame_index = 0
        self.frame_count = 0
        self.fps = 30.0
        self.current_image: Optional[QImage] = None
        self.is_playing = False
        self.output_dir: Optional[Path] = None
        self._play_config: PlayConfig = load_play_config()
        self._play_window: Optional[PlayModeWindow] = None

        self.ffmpeg_path = find_ffmpeg()
        self.ffprobe_path = find_ffprobe()
        # Which encoders this FFmpeg build really has; None until probed in
        # _startup_checks(), meaning "unknown - offer everything".
        self._available_encoders: Optional[set] = None

        # Translation registries, populated by _t / _t_items / _t_tab.
        self._translatables: List[Tuple[QWidget, str, str, Optional[Callable], dict]] = []
        self._translatable_items: List[Tuple[QComboBox, Sequence[Tuple[str, object]]]] = []
        self._translatable_tabs: List[Tuple[QTabWidget, int, str]] = []

        self._build_ui()
        self._build_menu()
        self._build_shortcuts()
        # Populate the estimate labels straight away, so the cards do not show
        # empty placeholder strips before the first clip is opened.
        self._update_estimates()
        self._refresh_dynamic_text()
        self._refresh_controls()

        QTimer.singleShot(0, self._startup_checks)

    # ================================================================== #
    # Translation plumbing
    # ================================================================== #

    def _t(self, widget, key: str, setter: str = "setText",
           transform: Optional[Callable[[str], str]] = None, **fmt):
        """Set a translated string on *widget* and remember how to redo it."""
        self._translatables.append((widget, key, setter, transform, fmt))
        self._apply_translation(widget, key, setter, transform, fmt)
        return widget

    @staticmethod
    def _apply_translation(widget, key: str, setter: str,
                           transform: Optional[Callable[[str], str]], fmt: dict) -> None:
        text = tr(key, **fmt)
        if transform is not None:
            text = transform(text)
        getattr(widget, setter)(text)

    def _t_items(self, combo: QComboBox, entries: Sequence[Tuple[str, object]]) -> QComboBox:
        """Fill a combo with translated labels while keeping stable item data.

        The data is what the rest of the app reads, so relabelling the combo
        can never change what gets exported.
        """
        combo.clear()
        for key, data in entries:
            combo.addItem(tr(key) if key else str(data), data)
        self._translatable_items.append((combo, list(entries)))
        return combo

    def _t_tab(self, tabs: QTabWidget, index: int, key: str) -> None:
        tabs.setTabText(index, tr(key))
        self._translatable_tabs.append((tabs, index, key))

    def _t_section(self, key: str) -> QLabel:
        """An uppercase micro-heading that re-translates itself."""
        return self._t(section_label(""), key, transform=str.upper)

    def retranslate(self) -> None:
        """Re-apply every registered string in the current language."""
        for widget, key, setter, transform, fmt in self._translatables:
            try:
                self._apply_translation(widget, key, setter, transform, fmt)
            except RuntimeError:
                continue                        # the widget is gone; skip it

        for combo, entries in self._translatable_items:
            try:
                blocked = combo.blockSignals(True)
                for index, (key, data) in enumerate(entries):
                    if key:
                        combo.setItemText(index, tr(key))
                combo.blockSignals(blocked)
            except RuntimeError:
                continue

        for tabs, index, key in self._translatable_tabs:
            try:
                tabs.setTabText(index, tr(key))
            except RuntimeError:
                continue

        # Anything computed rather than registered.
        self._refresh_codec_text()
        self._refresh_dynamic_text()
        self._update_estimates()
        self._update_play_button()
        self._update_timecode()
        self._refresh_controls()
        self.timeline.update()
        if self._play_window is not None:
            self._play_window.retranslate()

    def _refresh_dynamic_text(self) -> None:
        """Re-render labels whose content depends on current state."""
        if self.media is not None:
            self.file_label.setText(self.media.path.name)
        else:
            self.file_label.setText(tr("label.no_file"))
            self.media_label.setText("")

        if self.media is not None and self.frame_count > 0:
            self.media_label.setText(tr(
                "label.media_info", width=self.media.width, height=self.media.height,
                fps=f"{self.fps:.3f}", frames=self.frame_count,
                duration=format_timecode(self.frame_count / self.fps if self.fps else 0.0,
                                         True)))

        if self.ffmpeg_path:
            self.ffmpeg_badge.setText(tr("badge.ffmpeg",
                                         version=ffmpeg_version(self.ffmpeg_path)))
            self.ffmpeg_badge.setStyleSheet(f"color: {COLORS['success']};")
        else:
            self.ffmpeg_badge.setText(tr("badge.ffmpeg_missing"))
            self.ffmpeg_badge.setStyleSheet(f"color: {COLORS['danger']};")

        if self.current_image is None:
            self.canvas.set_placeholder(tr("canvas.drop_title"), tr("canvas.drop_sub"))

        self._refresh_quality_note()

        if not self._job_running():
            self.status_label.setText(tr("status.ready"))

    def _refresh_quality_note(self) -> None:
        """The note under the quality slider describes the balance preset."""
        key = QUALITY_NOTE_KEYS.get(self._current_quality_key(), "quality.balanced.note")
        self.quality_note.setText(tr(key))

    def _set_language(self, code: str) -> None:
        if not set_language(code):
            return
        self.retranslate()
        self.log(tr("log.language", name=language_name(code)))

    # ================================================================== #
    # Construction
    # ================================================================== #

    def _build_ui(self) -> None:
        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 8)
        root.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Vertical, central)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)

        upper = QWidget(splitter)
        upper_layout = QHBoxLayout(upper)
        upper_layout.setContentsMargins(0, 0, 0, 0)
        upper_layout.setSpacing(12)
        upper_layout.addWidget(self._build_stage(), 1)
        upper_layout.addWidget(self._build_sidebar(), 0)

        splitter.addWidget(upper)
        splitter.addWidget(self._build_console())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([700, 150])

        root.addWidget(splitter, 1)
        self.setCentralWidget(central)
        self._build_statusbar()

    # -- top / centre ------------------------------------------------------ #

    def _build_stage(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("Panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        layout.addLayout(self._build_file_row())

        self.canvas = VideoCanvas(panel)
        self.canvas.set_placeholder(tr("canvas.drop_title"), tr("canvas.drop_sub"))
        self.canvas.filesDropped.connect(self._handle_dropped_files)
        self.canvas.clicked.connect(lambda: self.canvas.setFocus())
        layout.addWidget(self.canvas, 1)

        layout.addLayout(self._build_transport_row())
        layout.addWidget(separator())
        layout.addLayout(self._build_timeline_block())
        return panel

    def _build_file_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)

        self.open_button = QPushButton()
        self._t(self.open_button, "btn.open_video")
        self.open_button.setObjectName("Primary")
        self.open_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_button.clicked.connect(self.open_video_dialog)

        self.file_label = QLabel(tr("label.no_file"))
        self.file_label.setObjectName("Heading")
        self.file_label.setSizePolicy(QSizePolicy.Policy.Expanding,
                                      QSizePolicy.Policy.Preferred)

        self.media_label = QLabel("")
        self.media_label.setObjectName("Hint")

        info_column = QVBoxLayout()
        info_column.setSpacing(1)
        info_column.addWidget(self.file_label)
        info_column.addWidget(self.media_label)

        self.ffmpeg_badge = QLabel("")
        self.ffmpeg_badge.setObjectName("Hint")
        self.ffmpeg_badge.setAlignment(Qt.AlignmentFlag.AlignRight
                                       | Qt.AlignmentFlag.AlignVCenter)

        self.btn_play_mode = QPushButton()
        self._t(self.btn_play_mode, "btn.play_mode")
        self._t(self.btn_play_mode, "tip.play_mode", "setToolTip")
        self.btn_play_mode.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_play_mode.clicked.connect(self.open_play_mode)

        row.addWidget(self.open_button)
        row.addLayout(info_column, 1)
        row.addWidget(self.btn_play_mode)
        row.addWidget(self.ffmpeg_badge)
        return row

    def _build_transport_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)

        def transport(text: str, tooltip_key: str, slot) -> QPushButton:
            button = QPushButton(text)
            button.setObjectName("Transport")
            self._t(button, tooltip_key, "setToolTip")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(slot)
            return button

        # The transport glyphs are symbols, so they stay as they are; only the
        # tooltips and the Play/Pause label need translating.
        self.btn_first = transport("|<", "tip.first_frame", lambda: self.seek_frame(0))
        self.btn_prev = transport("< 1f", "tip.prev_frame", lambda: self.step_frames(-1))
        self.btn_play = QPushButton(tr("btn.play"))
        self.btn_play.setObjectName("Transport")
        self.btn_play.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_play.clicked.connect(self.toggle_playback)
        self.btn_next = transport("1f >", "tip.next_frame", lambda: self.step_frames(1))
        self.btn_last = transport(">|", "tip.last_frame",
                                  lambda: self.seek_frame(self.frame_count - 1))

        self.timecode = QLabel("00:00:00.000 / 00:00:00.000")
        self.timecode.setObjectName("Timecode")

        self.frame_label = QLabel("")
        self.frame_label.setObjectName("Hint")

        self.btn_snapshot = QPushButton()
        self._t(self.btn_snapshot, "btn.save_frame")
        self._t(self.btn_snapshot, "tip.save_frame", "setToolTip")
        self.btn_snapshot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_snapshot.clicked.connect(self.save_current_frame)

        self.snapshot_format = QComboBox()
        self._t_items(self.snapshot_format,
                      [("snapshot.png", "png"), ("snapshot.jpg", "jpg")])
        self.snapshot_format.setFixedWidth(150)
        self.snapshot_format.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        for widget in (self.btn_first, self.btn_prev, self.btn_play,
                       self.btn_next, self.btn_last):
            row.addWidget(widget)
        row.addSpacing(10)
        row.addWidget(self.timecode)
        row.addWidget(self.frame_label)
        row.addStretch(1)
        row.addWidget(self.snapshot_format)
        row.addWidget(self.btn_snapshot)
        return row

    # -- bottom panel (timeline) ------------------------------------------- #

    def _build_timeline_block(self) -> QVBoxLayout:
        block = QVBoxLayout()
        block.setSpacing(8)

        header = QHBoxLayout()
        header.addWidget(self._t_section("section.segments"))
        self.segment_summary = QLabel("")
        self.segment_summary.setObjectName("Hint")
        header.addSpacing(10)
        header.addWidget(self.segment_summary, 1)
        block.addLayout(header)

        self.timeline = TimelineWidget()
        self.timeline.playheadMoved.connect(self._on_timeline_scrub)
        self.timeline.segmentsChanged.connect(self._on_segments_changed)
        self.timeline.selectionChanged.connect(self._on_segment_selected)
        block.addWidget(self.timeline)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)

        def make(text_key: str, tooltip_key: str, slot,
                 object_name: str = "") -> QPushButton:
            button = QPushButton()
            if object_name:
                button.setObjectName(object_name)
            self._t(button, text_key)
            self._t(button, tooltip_key, "setToolTip")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(slot)
            return button

        self.btn_add_segment = make("btn.add_segment", "tip.add_segment",
                                    self.add_segment)
        self.btn_set_in = make("btn.set_in", "tip.set_in",
                               lambda: self.set_segment_edge("in"))
        self.btn_set_out = make("btn.set_out", "tip.set_out",
                                lambda: self.set_segment_edge("out"))
        self.btn_del_segment = make("btn.delete_segment", "tip.delete_segment",
                                    self.delete_segment, "Danger")
        self.btn_clear_segments = make("btn.clear_segments", "tip.clear_segments",
                                       self.clear_segments, "Danger")

        for button in (self.btn_add_segment, self.btn_set_in, self.btn_set_out):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_del_segment)
        buttons.addWidget(self.btn_clear_segments)
        block.addLayout(buttons)
        return block

    # -- right sidebar ------------------------------------------------------ #

    def _build_sidebar(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(SIDEBAR_WIDTH)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        holder = QWidget()
        holder.setMaximumWidth(SIDEBAR_WIDTH - 16)
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(10)

        layout.addWidget(self._card_speed())
        layout.addWidget(self._card_quality())
        layout.addWidget(self._card_export_mode())
        layout.addWidget(self._card_output())
        layout.addStretch(1)

        # Every card exists now, so a codec can be applied: it touches the
        # quality tab, the speed choices and the Export Mode containers.
        # Availability is unknown until _startup_checks() probes FFmpeg.
        self._populate_codecs(None)

        scroll.setWidget(holder)
        return scroll

    def _card_speed(self) -> CollapsibleBox:
        card = CollapsibleBox("")
        self._t(card, "card.speed", "set_title")
        body = card.body()

        presets = QHBoxLayout()
        presets.setSpacing(5)
        self.speed_group = QButtonGroup(self)
        self.speed_group.setExclusive(True)
        for label, value in SPEED_PRESETS:
            button = QPushButton(label)            # "0.5x", "2x" - not translated
            button.setObjectName("Preset")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setChecked(abs(value - 1.0) < 1e-6)
            button.clicked.connect(lambda _=False, v=value: self.set_speed(v))
            self.speed_group.addButton(button)
            presets.addWidget(button)
        body.addLayout(presets)

        custom = QHBoxLayout()
        custom.setSpacing(8)
        caption = QLabel()
        caption.setObjectName("Hint")
        self._t(caption, "label.custom")
        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setRange(MIN_SPEED, MAX_SPEED)
        self.speed_spin.setSingleStep(0.05)
        self.speed_spin.setDecimals(2)
        self.speed_spin.setValue(1.0)
        self.speed_spin.setSuffix("x")
        self.speed_spin.setFixedWidth(88)
        self.speed_spin.valueChanged.connect(self._on_speed_spin)
        custom.addWidget(caption)
        custom.addStretch(1)
        custom.addWidget(self.speed_spin)
        body.addLayout(custom)

        self.speed_slider = SliderRow("", int(MIN_SPEED * 100), int(MAX_SPEED * 100),
                                      100, "x",
                                      formatter=lambda v: f"{v / 100:.2f}x")
        self._t(self.speed_slider.caption, "slider.playback_rate")
        self._t(self.speed_slider.slider, "tip.playback_rate", "setToolTip",
                min=f"{MIN_SPEED:g}", max=f"{MAX_SPEED:g}")
        self.speed_slider.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.speed_slider.valueChanged.connect(self._on_speed_slider)
        body.addWidget(self.speed_slider)

        body.addWidget(separator())
        body.addWidget(self._t_section("section.audio"))
        self.audio_combo = QComboBox()
        self._t_items(self.audio_combo, AUDIO_MODE_ITEMS)
        self.audio_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.audio_combo.setMinimumContentsLength(12)
        self._t(self.audio_combo, "tip.audio", "setToolTip")
        body.addWidget(self.audio_combo)

        self.speed_note = QLabel("")
        self.speed_note.setObjectName("Hint")
        self.speed_note.setWordWrap(True)
        body.addWidget(self.speed_note)
        return card

    def _card_quality(self) -> CollapsibleBox:
        card = CollapsibleBox("")
        self._t(card, "card.quality", "set_title")
        tabs = QTabWidget()
        tabs.addTab(self._tab_video_quality(), "")
        tabs.addTab(self._tab_image_batch(), "")
        self._t_tab(tabs, 0, "tab.video")
        self._t_tab(tabs, 1, "tab.images")
        card.addWidget(tabs)
        return card

    def _tab_video_quality(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 12, 10, 12)
        layout.setSpacing(9)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        # Items are filled by _populate_codecs() once the whole sidebar exists:
        # applying a codec also touches the Export Mode card, built later.
        codec_label = QLabel()
        codec_label.setObjectName("Hint")
        self._t(codec_label, "label.codec")
        self.codec_combo = QComboBox()
        self.codec_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.codec_combo.setMinimumContentsLength(12)
        self.codec_combo.view().setMinimumWidth(320)   # full names in the popup
        self._t(self.codec_combo, "tip.codec", "setToolTip")
        self.codec_combo.currentIndexChanged.connect(self._on_codec_changed)

        self.codec_note = QLabel("")
        self.codec_note.setObjectName("Hint")
        self.codec_note.setWordWrap(True)

        resolution_label = QLabel()
        resolution_label.setObjectName("Hint")
        self._t(resolution_label, "label.resolution")
        self.resolution_combo = QComboBox()
        # Only "Original" is a word; "1080p" and friends stay as they are.
        self._t_items(self.resolution_combo,
                      [("res.original" if label == "Original" else "", height)
                       for label, height in RESOLUTION_PRESETS])
        self._label_untranslated_resolutions()
        self.resolution_combo.currentIndexChanged.connect(self._update_estimates)

        balance_label = QLabel()
        balance_label.setObjectName("Hint")
        self._t(balance_label, "label.balance")
        self.quality_combo = QComboBox()
        self._t_items(self.quality_combo, QUALITY_PRESET_ITEMS)
        # Selected (and connected) at the end of this method: selecting a preset
        # touches quality_note, which does not exist yet.

        speed_label = QLabel()
        speed_label.setObjectName("Hint")
        self._t(speed_label, "label.encoder")
        # Holds the selected encoder's *own* speed values - x264 preset names,
        # SVT-AV1 numbers or libvpx/libaom cpu-used - filled per codec.
        self.speed_combo = QComboBox()
        self.speed_combo.currentIndexChanged.connect(self._on_encoder_speed_changed)

        grid.addWidget(codec_label, 0, 0)
        grid.addWidget(self.codec_combo, 0, 1)
        grid.addWidget(self.codec_note, 1, 0, 1, 2)
        grid.addWidget(resolution_label, 2, 0)
        grid.addWidget(self.resolution_combo, 2, 1)
        grid.addWidget(balance_label, 3, 0)
        grid.addWidget(self.quality_combo, 3, 1)
        grid.addWidget(speed_label, 4, 0)
        grid.addWidget(self.speed_combo, 4, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        # Range and caption follow the codec: CRF for most, q:v for mpeg4.
        self.crf_slider = SliderRow("", 18, 32, 23)
        self.crf_slider.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.crf_slider.valueChanged.connect(self._on_crf_changed)
        layout.addWidget(self.crf_slider)

        self.quality_note = QLabel("")
        self.quality_note.setObjectName("Hint")
        self.quality_note.setWordWrap(True)
        layout.addWidget(self.quality_note)
        layout.addStretch(1)

        # Now that quality_note exists, pick the default preset, then start
        # listening. Connecting first would fire _on_quality_preset during
        # construction, before the rest of the sidebar is built.
        self._select_quality("Balanced")
        self.quality_combo.currentIndexChanged.connect(self._on_quality_preset)
        return page

    def _label_untranslated_resolutions(self) -> None:
        """``_t_items`` renders keyless entries as their data (an int) - fix those.

        "1080p" is not a word to translate, but it is also not its own height,
        so the display text is set from the preset table instead.
        """
        blocked = self.resolution_combo.blockSignals(True)
        for index, (label, _height) in enumerate(RESOLUTION_PRESETS):
            if label != "Original":
                self.resolution_combo.setItemText(index, label)
        self.resolution_combo.blockSignals(blocked)

    def _tab_image_batch(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 12, 10, 12)
        layout.setSpacing(9)

        self.image_list = QListWidget()
        self.image_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.image_list.setMinimumHeight(96)
        self._t(self.image_list, "tip.image_list", "setToolTip")
        layout.addWidget(self.image_list)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        add = QPushButton()
        self._t(add, "btn.add_images")
        add.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        add.clicked.connect(self.add_images_dialog)
        remove = QPushButton()
        self._t(remove, "btn.remove")
        remove.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        remove.clicked.connect(self.remove_selected_images)
        clear = QPushButton()
        self._t(clear, "btn.clear")
        clear.setObjectName("Danger")
        clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        clear.clicked.connect(self._clear_image_list)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addWidget(clear)
        layout.addLayout(buttons)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        format_label = QLabel()
        format_label.setObjectName("Hint")
        self._t(format_label, "label.convert_to")
        self.image_format = QComboBox()
        self._t_items(self.image_format, IMAGE_FORMAT_ITEMS)
        self.image_format.setCurrentIndex(1)       # WebP

        width_label = QLabel()
        width_label.setObjectName("Hint")
        self._t(width_label, "label.max_width")
        self.image_width = QSpinBox()
        self.image_width.setRange(0, 16000)
        self.image_width.setSingleStep(100)
        self.image_width.setValue(0)
        self._t(self.image_width, "spin.original", "setSpecialValueText")
        self.image_width.setSuffix(" px")

        grid.addWidget(format_label, 0, 0)
        grid.addWidget(self.image_format, 0, 1)
        grid.addWidget(width_label, 1, 0)
        grid.addWidget(self.image_width, 1, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        self.image_quality = SliderRow("", 1, 100, 80, "%")
        self._t(self.image_quality.caption, "slider.image_quality")
        self.image_quality.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self.image_quality)

        self.image_strip = QCheckBox()
        self._t(self.image_strip, "check.strip_metadata")
        self.image_strip.setChecked(True)
        layout.addWidget(self.image_strip)

        note = QLabel()
        note.setObjectName("Hint")
        note.setWordWrap(True)
        self._t(note, "note.image_quality")
        layout.addWidget(note)

        self.btn_compress_images = QPushButton()
        self._t(self.btn_compress_images, "btn.compress_images")
        self.btn_compress_images.setObjectName("Primary")
        self.btn_compress_images.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_compress_images.clicked.connect(self.start_image_batch)
        layout.addWidget(self.btn_compress_images)
        layout.addStretch(1)
        return page

    def _clear_image_list(self) -> None:
        self.image_list.clear()
        self._refresh_controls()

    def _card_export_mode(self) -> CollapsibleBox:
        card = CollapsibleBox("")
        self._t(card, "card.export_mode", "set_title")
        body = card.body()

        self.radio_separate = QRadioButton()
        self._t(self.radio_separate, "radio.separate")
        self._t(self.radio_separate, "tip.separate", "setToolTip")
        self.radio_separate.setChecked(True)
        self.radio_merged = QRadioButton()
        self._t(self.radio_merged, "radio.merged")
        self._t(self.radio_merged, "tip.merged", "setToolTip")
        for radio in (self.radio_separate, self.radio_merged):
            radio.toggled.connect(self._update_estimates)
            body.addWidget(radio)

        body.addWidget(separator())
        container_row = QHBoxLayout()
        container_label = QLabel()
        container_label.setObjectName("Hint")
        self._t(container_label, "label.container")
        # Filled per codec by _rebuild_containers(): H.264 cannot go in WebM,
        # and VP9 is most at home there.
        self.container_combo = QComboBox()
        self.container_combo.setFixedWidth(110)
        self._container_chosen_by_user = False
        self.container_combo.currentIndexChanged.connect(self._on_container_changed)
        container_row.addWidget(container_label)
        container_row.addStretch(1)
        container_row.addWidget(self.container_combo)
        body.addLayout(container_row)

        self.export_note = QLabel("")
        self.export_note.setObjectName("Hint")
        self.export_note.setWordWrap(True)
        body.addWidget(self.export_note)
        return card

    def _card_output(self) -> CollapsibleBox:
        card = CollapsibleBox("")
        self._t(card, "card.output", "set_title")
        body = card.body()

        body.addWidget(self._t_section("section.destination"))
        row = QHBoxLayout()
        row.setSpacing(6)
        self.output_field = QLineEdit()
        self.output_field.setObjectName("PathField")
        self.output_field.setReadOnly(True)
        self._t(self.output_field, "placeholder.output", "setPlaceholderText")
        browse = QPushButton()
        self._t(browse, "btn.browse")
        browse.setFixedWidth(96)
        browse.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        browse.clicked.connect(self.choose_output_dir)
        row.addWidget(self.output_field, 1)
        row.addWidget(browse)
        body.addLayout(row)

        self.btn_export = QPushButton()
        self._t(self.btn_export, "btn.export")
        self.btn_export.setObjectName("Primary")
        self.btn_export.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_export.clicked.connect(self.start_export)
        body.addWidget(self.btn_export)

        self.btn_reveal = QPushButton()
        self._t(self.btn_reveal, "btn.reveal")
        self.btn_reveal.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_reveal.clicked.connect(self.reveal_output_dir)
        body.addWidget(self.btn_reveal)
        return card

    # -- console + status bar ---------------------------------------------- #

    def _build_console(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("Panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(7)

        header = QHBoxLayout()
        header.addWidget(self._t_section("section.log"))
        header.addStretch(1)
        clear = QPushButton()
        self._t(clear, "btn.clear_log")
        clear.setFixedWidth(80)
        clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        clear.clicked.connect(lambda: self.console.clear())
        header.addWidget(clear)
        layout.addLayout(header)

        self.console = QPlainTextEdit()
        self.console.setObjectName("Console")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(4000)
        self.console.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.console.setMinimumHeight(80)
        layout.addWidget(self.console, 1)
        return panel

    def _build_statusbar(self) -> None:
        bar = self.statusBar()
        self.status_label = QLabel(tr("status.ready"))
        self.status_label.setObjectName("Hint")

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedWidth(260)
        self.progress.setFormat("%p%")

        self.btn_cancel = QPushButton()
        self._t(self.btn_cancel, "btn.cancel")
        self.btn_cancel.setObjectName("Danger")
        self.btn_cancel.setFixedWidth(96)
        self.btn_cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_job)

        bar.addWidget(self.status_label, 1)
        bar.addPermanentWidget(self.progress)
        bar.addPermanentWidget(self.btn_cancel)

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("")
        self._t(file_menu, "menu.file", "setTitle")

        open_action = QAction(self)
        self._t(open_action, "menu.open_video")
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self.open_video_dialog)
        file_menu.addAction(open_action)

        images_action = QAction(self)
        self._t(images_action, "menu.add_images")
        images_action.triggered.connect(self.add_images_dialog)
        file_menu.addAction(images_action)

        file_menu.addSeparator()

        output_action = QAction(self)
        self._t(output_action, "menu.set_output")
        output_action.triggered.connect(self.choose_output_dir)
        file_menu.addAction(output_action)

        export_action = QAction(self)
        self._t(export_action, "menu.export")
        export_action.setShortcut(QKeySequence("Ctrl+E"))
        export_action.triggered.connect(self.start_export)
        file_menu.addAction(export_action)

        file_menu.addSeparator()
        quit_action = QAction(self)
        self._t(quit_action, "menu.quit")
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        # -- Play Mode ----------------------------------------------------- #
        play_menu = self.menuBar().addMenu("")
        self._t(play_menu, "menu.play", "setTitle")

        self._play_mode_action = QAction(self)
        self._t(self._play_mode_action, "menu.play_mode")
        self._play_mode_action.setShortcut(QKeySequence("F"))
        self._play_mode_action.triggered.connect(self.open_play_mode)
        play_menu.addAction(self._play_mode_action)

        play_settings_action = QAction(self)
        self._t(play_settings_action, "menu.play_settings")
        play_settings_action.triggered.connect(self.open_play_settings)
        play_menu.addAction(play_settings_action)

        # -- Language ------------------------------------------------------ #
        language_menu = self.menuBar().addMenu("")
        self._t(language_menu, "menu.language", "setTitle")
        self._language_group = QActionGroup(self)
        self._language_group.setExclusive(True)
        self._language_actions = {}
        active = current_language()
        for code, endonym in LANGUAGES:
            action = QAction(endonym, self)      # endonyms are never translated
            action.setCheckable(True)
            action.setChecked(code == active)
            action.triggered.connect(lambda _=False, c=code: self._set_language(c))
            self._language_group.addAction(action)
            language_menu.addAction(action)
            self._language_actions[code] = action

        help_menu = self.menuBar().addMenu("")
        self._t(help_menu, "menu.help", "setTitle")
        shortcuts_action = QAction(self)
        self._t(shortcuts_action, "menu.shortcuts")
        shortcuts_action.triggered.connect(self._show_shortcuts)
        help_menu.addAction(shortcuts_action)
        about_action = QAction(self)
        self._t(about_action, "menu.about")
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    def _build_shortcuts(self) -> None:
        bindings = [
            ("Space", self.toggle_playback),
            ("Left", lambda: self.step_frames(-1)),
            ("Right", lambda: self.step_frames(1)),
            ("Shift+Left", lambda: self.step_frames(-10)),
            ("Shift+Right", lambda: self.step_frames(10)),
            ("Ctrl+Left", lambda: self.step_frames(-int(self.fps))),
            ("Ctrl+Right", lambda: self.step_frames(int(self.fps))),
            ("Home", lambda: self.seek_frame(0)),
            ("End", lambda: self.seek_frame(self.frame_count - 1)),
            ("S", self.save_current_frame),
            ("A", self.add_segment),
            ("I", lambda: self.set_segment_edge("in")),
            ("O", lambda: self.set_segment_edge("out")),
            ("Delete", self.delete_segment),
        ]
        self._shortcuts = []
        for sequence, slot in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)

    # ================================================================== #
    # Startup / environment
    # ================================================================== #

    def _startup_checks(self) -> None:
        self.log(tr("log.ready"))
        if self.ffmpeg_path:
            self.log(tr("log.using", path=self.ffmpeg_path))
            # An empty set means the probe failed - treat that as "unknown"
            # rather than greying out every encoder.
            available = available_encoders(self.ffmpeg_path) or None
            self._populate_codecs(available)
            if available is not None:
                usable = [p.encoder for p in ENCODER_PROFILES if p.encoder in available]
                self.log(tr("log.encoders_available", names=", ".join(usable) or "-"))
            if available is not None and "libx264" not in available:
                self.log(tr("log.encoder_fallback", encoder=self.video_encoder))
            else:
                self.log(tr("log.encoder", name=self.video_encoder))
        else:
            self.log(tr("log.ffmpeg_missing"))
        self._refresh_dynamic_text()
        if not self.ffmpeg_path:
            self._warn_missing_ffmpeg()
        self._refresh_controls()

    def _warn_missing_ffmpeg(self) -> None:
        error = FFmpegNotFoundError("ffmpeg")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("dlg.ffmpeg_missing_title"))
        box.setText(tr("dlg.ffmpeg_missing_text"))
        box.setInformativeText(tr("dlg.ffmpeg_missing_info", hint=error.hint))
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    # ================================================================== #
    # File handling
    # ================================================================== #

    def open_video_dialog(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXTENSIONS))
        path, _ = QFileDialog.getOpenFileName(
            self, tr("dlg.open_video"), str(self.output_dir or Path.home()),
            f"{tr('dlg.video_filter', patterns=patterns)};;{tr('dlg.all_files')}")
        if path:
            self.open_video(Path(path))

    def open_video(self, path: Path) -> None:
        """Load *path* into the preview and reset the timeline."""
        if not path.exists():
            self._error(tr("dlg.file_missing_title"),
                        tr("dlg.file_missing_text", path=path))
            return
        if self._job_running():
            self._error(tr("dlg.busy_title"), tr("dlg.busy_text"))
            return

        self._close_play_window()
        self._stop_decoder()
        self.current_image = None
        self.canvas.clear()
        self.canvas.set_placeholder(tr("canvas.loading"), path.name)

        info: Optional[MediaInfo] = None
        if self.ffprobe_path:
            try:
                info = probe_media(path, self.ffprobe_path)
            except Exception as exc:
                self.log(tr("log.probe_failed", error=exc))

        self.media = info or MediaInfo(path=path)
        self.file_label.setText(path.name)
        self.output_dir = self.output_dir or path.parent
        self.output_field.setText(str(self.output_dir))

        self.decoder = DecoderThread(path, self)
        # Preview at whatever the Speed Multiplier is already set to.
        self.decoder.set_speed(self.current_speed())
        self.decoder.opened.connect(self._on_decoder_opened)
        self.decoder.frameReady.connect(self._on_frame_ready)
        self.decoder.playbackEnded.connect(self._on_playback_ended)
        self.decoder.error.connect(self._on_decoder_error)
        self.decoder.start()

        self.log(tr("log.opened", path=path))
        if info:
            self.log(f"  {info.summary()}  ({format_size(info.size_bytes)})")

    def _handle_dropped_files(self, paths: List[Path]) -> None:
        videos = [p for p in paths if p.suffix.lower() in VIDEO_EXTENSIONS]
        images = [p for p in paths if p.suffix.lower() in IMAGE_EXTENSIONS]
        if videos:
            self.open_video(videos[0])
            if len(videos) > 1:
                self.log(tr("log.only_first_video", count=len(videos)))
        if images:
            self.add_images(images)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = []
        for url in event.mimeData().urls():
            if url.isLocalFile():
                candidate = Path(url.toLocalFile())
                if candidate.suffix.lower() in VIDEO_EXTENSIONS | IMAGE_EXTENSIONS:
                    paths.append(candidate)
        if paths:
            self._handle_dropped_files(paths)
            event.acceptProposedAction()

    # ================================================================== #
    # Decoder callbacks
    # ================================================================== #

    @pyqtSlot(int, float, int, int)
    def _on_decoder_opened(self, frame_count: int, fps: float,
                           width: int, height: int) -> None:
        self.frame_count = frame_count
        self.fps = fps
        duration = frame_count / fps if fps else 0.0

        if self.media is not None:
            # Trust OpenCV for frame geometry; it is what stepping is based on.
            self.media.fps = fps
            self.media.frame_count = frame_count
            if not self.media.duration:
                self.media.duration = duration
            if not self.media.width:
                self.media.width, self.media.height = width, height
            if not self.media.size_bytes and self.media.path.exists():
                self.media.size_bytes = self.media.path.stat().st_size

        self.timeline.set_media(duration, fps)
        self.media_label.setText(tr(
            "label.media_info", width=width, height=height, fps=f"{fps:.3f}",
            frames=frame_count, duration=format_timecode(duration, True)))
        self.frame_index = 0
        self._refresh_controls()
        self._update_timecode()
        self._update_estimates()

    @pyqtSlot(int, QImage)
    def _on_frame_ready(self, index: int, image: QImage) -> None:
        self.frame_index = index
        self.current_image = image
        self.canvas.set_image(image)
        self.timeline.set_playhead(index / self.fps if self.fps else 0.0)
        self._update_timecode()

    @pyqtSlot()
    def _on_playback_ended(self) -> None:
        self.is_playing = False
        self._update_play_button()

    @pyqtSlot(str)
    def _on_decoder_error(self, message: str) -> None:
        self.log(tr("log.decoder_error", error=message))
        self.canvas.set_placeholder(tr("canvas.open_failed"), message)
        self._error(tr("dlg.playback_error_title"), message)

    # ================================================================== #
    # Transport
    # ================================================================== #

    def toggle_playback(self) -> None:
        if not self.decoder or self.frame_count <= 0:
            return
        if self.is_playing:
            self.decoder.pause()
            self.is_playing = False
            self._update_play_button()
        else:
            start = 0 if self.frame_index >= self.frame_count - 1 else None
            self.decoder.start_playback(from_index=start)
            self.is_playing = True
            self._update_play_button()

    def step_frames(self, delta: int) -> None:
        if not self.decoder or self.frame_count <= 0:
            return
        if self.is_playing:
            self.decoder.pause()
            self.is_playing = False
            self._update_play_button()
        self.seek_frame(self.frame_index + delta)

    def seek_frame(self, index: int) -> None:
        if not self.decoder or self.frame_count <= 0:
            return
        index = max(0, min(self.frame_count - 1, int(index)))
        self.decoder.seek_to(index)

    def _on_timeline_scrub(self, seconds: float) -> None:
        if self.is_playing:
            self.decoder.pause()
            self.is_playing = False
            self._update_play_button()
        self.seek_frame(int(round(seconds * self.fps)))

    def _update_timecode(self) -> None:
        current = self.frame_index / self.fps if self.fps else 0.0
        total = self.frame_count / self.fps if self.fps else 0.0
        self.timecode.setText(
            f"{format_timecode(current, True)} / {format_timecode(total, True)}")
        self.frame_label.setText(tr("label.frame_counter", index=self.frame_index,
                                    total=max(0, self.frame_count - 1)))

    # ================================================================== #
    # Play Mode (fullscreen watching with audio)
    # ================================================================== #

    def open_play_mode(self) -> None:
        """Open the current video in fullscreen Play Mode at the current playhead."""
        if not self.media or self.frame_count <= 0:
            return
        if self._job_running():
            self._error(tr("dlg.busy_title"), tr("dlg.busy_text"))
            return

        if self._play_window is not None:
            self._play_window.raise_()
            self._play_window.activateWindow()
            return

        if self.is_playing and self.decoder is not None:
            self.decoder.pause()
            self.is_playing = False
            self._update_play_button()

        start_sec = self.frame_index / self.fps if self.fps else 0.0
        duration = self.timeline.duration or self.media.duration

        window = PlayModeWindow(
            media_path=self.media.path,
            start_seconds=start_sec,
            duration_seconds=duration,
            config=self._play_config,
            parent=None,
        )
        window.setWindowIcon(self.windowIcon())
        window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        window.configChanged.connect(self._on_play_config_changed)
        window.playbackError.connect(
            lambda msg: self.log(tr("log.play_error", error=msg)))
        window.closedAt.connect(self._on_play_mode_closed)

        self._play_window = window
        self.log(tr("log.play_mode_enter",
                    timecode=format_timecode(start_sec, True)))
        window.start_fullscreen()

    def open_play_settings(self) -> None:
        """Configure Play Mode jump seconds and hold-to-speed shortcuts."""
        dialog = PlaySettingsDialog(self._play_config, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_config:
            self._play_config = dialog.result_config
            save_play_config(self._play_config)
            if self._play_window is not None:
                self._play_window.apply_config(self._play_config)

    @pyqtSlot(object)
    def _on_play_config_changed(self, config: PlayConfig) -> None:
        self._play_config = config.copy()

    @pyqtSlot(float)
    def _on_play_mode_closed(self, seconds: float) -> None:
        self._play_window = None
        if self.decoder is not None and self.frame_count > 0 and self.fps > 0:
            self.seek_frame(int(round(seconds * self.fps)))
            self.log(tr("log.play_mode_exit",
                        timecode=format_timecode(seconds, True)))
        self.raise_()
        self.activateWindow()

    def _close_play_window(self) -> None:
        if self._play_window is not None:
            window = self._play_window
            self._play_window = None
            try:
                window.closedAt.disconnect(self._on_play_mode_closed)
            except (TypeError, RuntimeError):
                pass
            window.close()

    # ================================================================== #
    # Snapshots
    # ================================================================== #

    def save_current_frame(self) -> None:
        if self.current_image is None or self.media is None:
            self._error(tr("dlg.no_frame_title"), tr("dlg.no_frame_text"))
            return

        folder = self._ensure_output_dir()
        if folder is None:
            return

        use_png = self.snapshot_format.currentIndex() == 0
        stamp = format_frame_stamp(self.frame_index / self.fps if self.fps else 0.0,
                                   self.fps)
        extension = ".png" if use_png else ".jpg"
        stem = sanitize_stem(self.media.path.stem)
        target = folder / f"{stem}_snapshot_{stamp}{extension}"
        index = 1
        while target.exists():
            target = folder / f"{stem}_snapshot_{stamp}_{index}{extension}"
            index += 1

        ok = self.current_image.save(str(target), "PNG" if use_png else "JPG",
                                     -1 if use_png else 95)
        if ok:
            size = target.stat().st_size
            self.log(tr("log.saved_frame", index=self.frame_index, name=target.name,
                        size=format_size(size)))
            self.status_label.setText(tr("status.saved", name=target.name))
        else:
            self._error(tr("dlg.snapshot_failed_title"),
                        tr("dlg.snapshot_failed_text", path=target))

    # ================================================================== #
    # Segments
    # ================================================================== #

    def add_segment(self) -> None:
        if self.timeline.duration <= 0:
            return
        index = self.timeline.add_segment()
        if index >= 0:
            self.log(tr("log.added_segment", index=index + 1))

    def delete_segment(self) -> None:
        if self.timeline.remove_selected():
            self.log(tr("log.deleted_segment"))

    def clear_segments(self) -> None:
        if not self.timeline.segments():
            return
        self.timeline.clear_segments()
        self.log(tr("log.cleared_segments"))

    def set_segment_edge(self, edge: str) -> None:
        """Snap the selected segment's in or out point to the playhead."""
        segments = self.timeline.segments()
        index = self.timeline.selected_index
        if not (0 <= index < len(segments)):
            if self.timeline.duration <= 0:
                return
            # Nothing selected: start a new segment at the playhead.
            self.add_segment()
            return
        seg = segments[index]
        playhead = self.timeline.playhead
        if edge == "in":
            self.timeline.set_selected_bounds(playhead, max(seg.end, playhead + 0.04))
        else:
            self.timeline.set_selected_bounds(min(seg.start, playhead - 0.04), playhead)

    def _on_segments_changed(self) -> None:
        self._update_estimates()
        self._refresh_controls()

    def _on_segment_selected(self, index: int) -> None:
        self._refresh_controls()
        self._update_estimates()

    # ================================================================== #
    # Settings plumbing
    # ================================================================== #

    def current_speed(self) -> float:
        return float(self.speed_spin.value())

    def set_speed(self, value: float) -> None:
        self.speed_spin.blockSignals(True)
        self.speed_spin.setValue(value)
        self.speed_spin.blockSignals(False)
        self.speed_slider.slider.blockSignals(True)
        self.speed_slider.setValue(int(round(value * 100)))
        self.speed_slider.slider.blockSignals(False)
        self._sync_speed_presets(value)
        self._apply_playback_speed()
        self._update_estimates()

    def _on_speed_spin(self, value: float) -> None:
        self.speed_slider.slider.blockSignals(True)
        self.speed_slider.setValue(int(round(value * 100)))
        self.speed_slider.slider.blockSignals(False)
        self._sync_speed_presets(value)
        self._apply_playback_speed()
        self._update_estimates()

    def _on_speed_slider(self, value: int) -> None:
        speed = value / 100.0
        self.speed_spin.blockSignals(True)
        self.speed_spin.setValue(speed)
        self.speed_spin.blockSignals(False)
        self._sync_speed_presets(speed)
        self._apply_playback_speed()
        self._update_estimates()

    def _apply_playback_speed(self) -> None:
        """Push the multiplier to the preview decoder; applies mid-playback too."""
        speed = self.current_speed()
        if self.decoder is not None:
            self.decoder.set_speed(speed)
        self._update_play_button()

    def _update_play_button(self) -> None:
        """Label the transport button with the rate it will actually play at."""
        speed = self.current_speed()
        if self.is_playing:
            self.btn_play.setText(tr("btn.pause"))
        else:
            self.btn_play.setText(tr("btn.play") if abs(speed - 1.0) < 1e-6
                                  else tr("btn.play_rate", speed=f"{speed:g}"))
        self.btn_play.setToolTip(tr("tip.play", speed=f"{speed:g}"))

    def _sync_speed_presets(self, speed: float) -> None:
        self.speed_group.setExclusive(False)
        for button, (_label, value) in zip(self.speed_group.buttons(), SPEED_PRESETS):
            button.setChecked(abs(value - speed) < 1e-6)
        self.speed_group.setExclusive(True)

    def _current_quality_key(self) -> str:
        data = self.quality_combo.currentData()
        return str(data) if data else "Balanced"

    def _select_quality(self, key: str, apply: bool = False) -> None:
        """Select a quality preset by its stable key, whatever the language.

        By default this only moves the combo - used when an edit to CRF or the
        encoder preset flips the balance to "Custom", where re-applying the
        preset would immediately undo what the user just changed. Pass
        ``apply=True`` to also push the preset's CRF and encoder values.
        """
        index = self.quality_combo.findData(key)
        if index < 0:
            return
        if index != self.quality_combo.currentIndex():
            blocked = self.quality_combo.blockSignals(True)
            self.quality_combo.setCurrentIndex(index)
            self.quality_combo.blockSignals(blocked)
        if apply:
            self._on_quality_preset(index)
        else:
            self._refresh_quality_note()

    def _on_quality_preset(self, _index: int) -> None:
        """Apply a balance preset using the *current encoder's* own values."""
        key = self._current_quality_key()
        self._refresh_quality_note()
        if key == "Custom":
            return
        profile = self._current_profile()
        blocked = self.crf_slider.slider.blockSignals(True)
        self.crf_slider.setValue(profile.quality_presets[key])
        self.crf_slider.slider.blockSignals(blocked)
        if profile.has_speed:
            index = self.speed_combo.findData(profile.speed_presets[key])
            if index >= 0:
                blocked = self.speed_combo.blockSignals(True)
                self.speed_combo.setCurrentIndex(index)
                self.speed_combo.blockSignals(blocked)
        self._update_estimates()

    def _on_crf_changed(self, _value: int) -> None:
        if self._current_quality_key() != "Custom":
            self._select_quality("Custom")
        self._update_estimates()

    def _on_encoder_speed_changed(self, _index: int) -> None:
        # Only user edits reach here: programmatic changes block signals.
        self._select_quality("Custom")

    # -- codec picker ------------------------------------------------------ #

    @property
    def video_encoder(self) -> str:
        """FFmpeg name of the selected video encoder, e.g. ``libx264``."""
        return self._current_profile().encoder

    def _current_profile(self) -> EncoderProfile:
        encoder = self.codec_combo.currentData() if hasattr(self, "codec_combo") else None
        return (encoder_profile(str(encoder)) if encoder else None) or ENCODER_PROFILES[0]

    def _codec_label(self, profile: EncoderProfile) -> str:
        label = f"{profile.codec}  \u00b7  {profile.encoder}"
        if (self._available_encoders is not None
                and profile.encoder not in self._available_encoders):
            label += "  (" + tr("codec.unavailable") + ")"
        return label

    def _populate_codecs(self, available: Optional[set]) -> None:
        """(Re)fill the codec picker, greying out encoders this build lacks."""
        self._available_encoders = available
        previous = self.codec_combo.currentData()
        blocked = self.codec_combo.blockSignals(True)
        self.codec_combo.clear()
        model = self.codec_combo.model()
        for row, profile in enumerate(ENCODER_PROFILES):
            self.codec_combo.addItem(self._codec_label(profile), profile.encoder)
            if available is not None and profile.encoder not in available:
                model.item(row).setEnabled(False)

        if previous and (available is None or previous in available):
            choice = previous
        elif available is None:
            choice = ENCODER_PROFILES[0].encoder
        else:
            choice = pick_video_encoder(self.ffmpeg_path)
        self.codec_combo.setCurrentIndex(max(0, self.codec_combo.findData(choice)))
        self.codec_combo.blockSignals(blocked)
        self._apply_codec_profile()

    def _on_codec_changed(self, _index: int) -> None:
        self._apply_codec_profile()

    def _apply_codec_profile(self) -> None:
        """Re-point every codec-dependent control at the selected encoder."""
        profile = self._current_profile()
        self._rebuild_speed_items(profile)

        blocked = self.crf_slider.slider.blockSignals(True)
        self.crf_slider.setRange(*profile.quality_range)
        self.crf_slider.slider.blockSignals(blocked)
        self._refresh_quality_caption()

        self._rebuild_containers(profile)

        # Re-apply the balance preset in this encoder's units. A Custom value
        # does not carry over: CRF 23 means something different to x264 and
        # to VP9, so it restarts from Balanced instead of silently changing.
        key = self._current_quality_key()
        self._select_quality("Balanced" if key == "Custom" else key, apply=True)
        self._refresh_codec_note()

    def _speed_label(self, profile: EncoderProfile, index: int, value: str) -> str:
        if profile.speed_flag == "-cpu-used":
            text = "cpu-used " + value
        elif value.isdigit():
            text = "preset " + value
        else:
            text = value
        last = len(profile.speed_options) - 1
        if index == 0:
            text += "  \u00b7  " + tr("speed.fastest")
        elif index == last:
            text += "  \u00b7  " + tr("speed.slowest")
        elif value == profile.default_speed:
            text += "  \u00b7  " + tr("speed.balanced")
        return text

    def _rebuild_speed_items(self, profile: EncoderProfile) -> None:
        """Offer exactly the speed values this encoder understands."""
        previous = self.speed_combo.currentData()
        blocked = self.speed_combo.blockSignals(True)
        self.speed_combo.clear()
        if profile.has_speed:
            for index, value in enumerate(profile.speed_options):
                self.speed_combo.addItem(self._speed_label(profile, index, value), value)
            keep = previous if previous in profile.speed_options else profile.default_speed
            self.speed_combo.setCurrentIndex(max(0, self.speed_combo.findData(keep)))
            self.speed_combo.setEnabled(True)
            self.speed_combo.setToolTip(tr("tip.encoder_speed"))
        else:
            self.speed_combo.addItem("\u2014", "")
            self.speed_combo.setEnabled(False)
            self.speed_combo.setToolTip(tr("tip.speed_na"))
        self.speed_combo.blockSignals(blocked)

    def _rebuild_containers(self, profile: EncoderProfile) -> None:
        """Offer only containers this codec can go in.

        Switching codec moves to that codec's natural container (WebM for VP9)
        unless the user picked one themselves and it is still valid.
        """
        current = self.container_combo.currentText()
        if self._container_chosen_by_user and current in profile.containers:
            target = current
        else:
            target = profile.containers[0]
        blocked = self.container_combo.blockSignals(True)
        self.container_combo.clear()
        self.container_combo.addItems(list(profile.containers))
        self.container_combo.setCurrentText(target)
        self.container_combo.blockSignals(blocked)

    def _on_container_changed(self, _index: int) -> None:
        # Only user edits reach here: programmatic changes block signals.
        self._container_chosen_by_user = True
        self._refresh_codec_note()

    def _refresh_quality_caption(self) -> None:
        key = ("slider.qscale" if self._current_profile().quality_flag == "-q:v"
               else "slider.crf")
        self.crf_slider.caption.setText(tr(key))

    def _refresh_codec_note(self) -> None:
        profile = self._current_profile()
        text = tr(CODEC_NOTE_KEYS.get(profile.encoder, "codec.h264.note"))
        if self.container_combo.currentText() == ".webm":
            text += " " + tr("note.webm_audio")
        self.codec_note.setText(text)

    def _refresh_codec_text(self) -> None:
        """Re-label the codec-dependent controls after a language switch."""
        blocked = self.codec_combo.blockSignals(True)
        for row, profile in enumerate(ENCODER_PROFILES):
            if row < self.codec_combo.count():
                self.codec_combo.setItemText(row, self._codec_label(profile))
        self.codec_combo.blockSignals(blocked)
        self._rebuild_speed_items(self._current_profile())   # keeps the selection
        self._refresh_quality_caption()
        self._refresh_codec_note()

    def current_settings(self) -> ExportSettings:
        """Read the sidebar into an :class:`ExportSettings`."""
        height = self.resolution_combo.currentData()
        audio_mode = self.audio_combo.currentData()
        profile = self._current_profile()
        container = self.container_combo.currentText() or profile.containers[0]
        speed = self.speed_combo.currentData() if profile.has_speed else ""
        return ExportSettings(
            speed=float(self.speed_spin.value()),
            audio_mode=audio_mode if audio_mode in AUDIO_MODES else "resample",
            scale_height=int(height or 0),
            crf=self.crf_slider.value(),
            preset=str(speed or profile.default_speed),
            video_codec=profile.encoder,
            audio_codec=audio_codec_for(container, self.ffmpeg_path),
            container=container,
        )

    def _update_estimates(self) -> None:
        speed = float(self.speed_spin.value())
        segments = self.timeline.segments()
        source = (sum(s.duration for s in segments) if segments
                  else self.timeline.duration)
        output = source / speed if speed else source

        if segments:
            self.segment_summary.setText(tr(
                "seg.summary_n", count=len(segments),
                duration=format_timecode(source, True)))
        else:
            self.segment_summary.setText(tr("seg.summary_none"))

        if self.timeline.duration > 0:
            self.speed_note.setText(tr("note.speed", speed=f"{speed:g}",
                                       duration=format_timecode(output, True)))
        else:
            self.speed_note.setText(tr("note.speed_idle"))

        if not segments:
            self.export_note.setText(tr("note.export_whole"))
        elif self.radio_merged.isChecked():
            self.export_note.setText(tr("note.export_merged", count=len(segments),
                                        duration=format_timecode(output, True)))
        else:
            self.export_note.setText(tr("note.export_separate", count=len(segments),
                                        last=f"{len(segments):02d}"))

    def _refresh_controls(self) -> None:
        has_video = self.frame_count > 0 and self.decoder is not None
        busy = self._job_running()
        has_segment = 0 <= self.timeline.selected_index < len(self.timeline.segments())

        for widget in (self.btn_first, self.btn_prev, self.btn_play, self.btn_next,
                       self.btn_last, self.btn_snapshot, self.btn_add_segment,
                       self.btn_play_mode):
            widget.setEnabled(has_video and not busy)
        if hasattr(self, "_play_mode_action"):
            self._play_mode_action.setEnabled(has_video and not busy)

        self.btn_set_in.setEnabled(has_video and not busy)
        self.btn_set_out.setEnabled(has_video and not busy)
        self.btn_del_segment.setEnabled(has_segment and not busy)
        self.btn_clear_segments.setEnabled(bool(self.timeline.segments()) and not busy)
        self.btn_export.setEnabled(has_video and not busy and bool(self.ffmpeg_path))
        self.btn_compress_images.setEnabled(self.image_list.count() > 0 and not busy)
        self.open_button.setEnabled(not busy)
        self.btn_cancel.setEnabled(busy)

        self.btn_export.setToolTip(tr("tip.export") if self.ffmpeg_path
                                   else tr("tip.export_disabled"))

    # ================================================================== #
    # Output folder
    # ================================================================== #

    def choose_output_dir(self) -> None:
        start = str(self.output_dir or (self.media.path.parent if self.media
                                        else Path.home()))
        folder = QFileDialog.getExistingDirectory(self, tr("dlg.choose_output"), start)
        if folder:
            self.output_dir = Path(folder)
            self.output_field.setText(folder)
            self.log(tr("log.output_folder", path=folder))

    def _ensure_output_dir(self) -> Optional[Path]:
        if self.output_dir and self.output_dir.is_dir():
            return self.output_dir
        self.choose_output_dir()
        if self.output_dir and self.output_dir.is_dir():
            return self.output_dir
        self._error(tr("dlg.no_output_title"), tr("dlg.no_output_text"))
        return None

    def reveal_output_dir(self) -> None:
        if not (self.output_dir and self.output_dir.is_dir()):
            self._error(tr("dlg.no_output_title"), tr("dlg.no_output_text"))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output_dir)))

    # ================================================================== #
    # Images
    # ================================================================== #

    def add_images_dialog(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(IMAGE_EXTENSIONS))
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("dlg.add_images"), str(self.output_dir or Path.home()),
            f"{tr('dlg.image_filter', patterns=patterns)};;{tr('dlg.all_files')}")
        if paths:
            self.add_images([Path(p) for p in paths])

    def add_images(self, paths: List[Path]) -> None:
        existing = {self.image_list.item(i).data(Qt.ItemDataRole.UserRole)
                    for i in range(self.image_list.count())}
        added = 0
        for path in paths:
            key = str(path.resolve())
            if key in existing:
                continue
            item = QListWidgetItem(path.name)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(key)
            self.image_list.addItem(item)
            existing.add(key)
            added += 1
        if added:
            self.log(tr("log.added_images", count=added))
        self._refresh_controls()

    def remove_selected_images(self) -> None:
        for item in self.image_list.selectedItems():
            self.image_list.takeItem(self.image_list.row(item))
        self._refresh_controls()

    def _queued_images(self) -> List[Path]:
        return [Path(self.image_list.item(i).data(Qt.ItemDataRole.UserRole))
                for i in range(self.image_list.count())]

    def start_image_batch(self) -> None:
        if self._job_running():
            return
        files = self._queued_images()
        if not files:
            self._error(tr("dlg.no_images_title"), tr("dlg.no_images_text"))
            return
        folder = self._ensure_output_dir()
        if folder is None:
            return

        settings = ImageSettings(
            output_format=str(self.image_format.currentData() or "Keep original"),
            quality=self.image_quality.value(),
            max_width=self.image_width.value(),
            strip_metadata=self.image_strip.isChecked(),
        )
        self.log(tr("log.compressing", count=len(files), folder=folder))
        worker = ImageBatchWorker(files, folder, settings, self)
        self._start_worker(worker, tr("status.compressing", count=len(files)))

    # ================================================================== #
    # Video export
    # ================================================================== #

    def start_export(self) -> None:
        if self._job_running():
            return
        if not self.ffmpeg_path:
            self._warn_missing_ffmpeg()
            return
        if not self.media or self.frame_count <= 0:
            self._error(tr("dlg.nothing_export_title"), tr("dlg.nothing_export_text"))
            return

        folder = self._ensure_output_dir()
        if folder is None:
            return

        if self.is_playing:
            self.toggle_playback()

        settings = self.current_settings()
        ranges = self.timeline.sorted_ranges()
        merge = self.radio_merged.isChecked()
        duration = self.timeline.duration or self.media.duration

        try:
            tasks = build_export_plan(
                src=self.media.path,
                out_dir=folder,
                settings=settings,
                segments=ranges,
                merge=merge,
                has_audio=self.media.has_audio,
                source_duration=duration,
            )
        except Exception as exc:
            self._error(tr("dlg.build_failed_title"), f"{type(exc).__name__}: {exc}")
            return

        if not tasks:
            self._error(tr("dlg.nothing_export_title"), tr("dlg.nothing_export_empty"))
            return

        if ranges:
            mode = tr("plan.merged") if merge else tr("plan.separate")
            plan = tr("plan.segments", count=len(ranges), mode=mode)
        else:
            plan = tr("plan.whole_clip")
        profile = encoder_profile(settings.video_codec)
        message = tr("log.export", plan=plan, speed=f"{settings.speed:g}",
                     encoder=f"{profile.codec} ({profile.encoder})" if profile
                     else settings.video_codec,
                     crf=settings.crf, preset=settings.preset or "-")
        if settings.scale_height:
            message += tr("log.export_scaled", height=settings.scale_height)
        self.log(message)

        worker = FFmpegWorker(tasks, self.ffmpeg_path, self)
        self._start_worker(worker, tr("status.exporting", count=len(tasks)))

    # ================================================================== #
    # Worker lifecycle
    # ================================================================== #

    def _job_running(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def _start_worker(self, worker, status: str) -> None:
        self.worker = worker
        worker.log.connect(self.log)
        worker.progress.connect(self.progress.setValue)
        worker.status.connect(self.status_label.setText)
        worker.file_done.connect(lambda path: self.status_label.setText(
            tr("status.wrote", name=Path(path).name)))
        worker.finished_job.connect(self._on_job_finished)
        worker.finished.connect(self._refresh_controls)

        self.progress.setValue(0)
        self.status_label.setText(status)
        self._refresh_controls()
        worker.start()

    @pyqtSlot(bool, str)
    def _on_job_finished(self, success: bool, message: str) -> None:
        self.log(("OK  " if success else "!!  ") + message)
        self.status_label.setText(message)
        if success:
            self.progress.setValue(100)
        else:
            self.progress.setValue(0)
            if "Cancelled" not in message:
                self._error(tr("dlg.job_failed_title"), message)
        self.worker = None
        self._refresh_controls()

    def cancel_job(self) -> None:
        if self._job_running():
            self.log(tr("log.cancelling"))
            self.status_label.setText(tr("status.cancelling"))
            self.worker.cancel()

    # ================================================================== #
    # Misc helpers
    # ================================================================== #

    def log(self, message: str) -> None:
        """Append a line to the terminal-style console."""
        self.console.appendPlainText(message)
        scrollbar = self.console.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _error(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    def _show_about(self) -> None:
        QMessageBox.information(
            self, tr("dlg.about_title"),
            tr("dlg.about_body",
               ffmpeg=(ffmpeg_version(self.ffmpeg_path) if self.ffmpeg_path
                       else tr("badge.ffmpeg_missing")),
               python=sys.version.split()[0]))

    def _show_shortcuts(self) -> None:
        rows = [
            ("Space", tr("sc.play")),
            ("← / →", tr("sc.step_frame")),
            ("Shift + ← / →", tr("sc.step_10")),
            ("Ctrl + ← / →", tr("sc.step_second")),
            ("Home / End", tr("sc.first_last")),
            ("S", tr("sc.save_frame")),
            ("A", tr("sc.add_segment")),
            ("I / O", tr("sc.set_in_out")),
            ("Delete", tr("sc.delete")),
            ("Ctrl + O", tr("sc.open")),
            ("Ctrl + E", tr("sc.export")),
            ("F", tr("sc.play_mode")),
            ("← / → (Play)", tr("sc.play_jump")),
            ("0–4 / Custom", tr("sc.play_hold_speed")),
            ("Esc (Play)", tr("sc.play_exit")),
        ]
        body = "".join(f"<tr><td><b>{key}</b></td><td>{text}</td></tr>"
                       for key, text in rows)
        QMessageBox.information(self, tr("dlg.shortcuts_title"),
                                f"<table cellpadding=4>{body}</table>")

    # ================================================================== #
    # Shutdown
    # ================================================================== #

    def _stop_decoder(self) -> None:
        if self.decoder is not None:
            self.is_playing = False
            self._update_play_button()
            try:
                self.decoder.shutdown()
            except RuntimeError:
                pass
            self.decoder = None
        self.frame_count = 0
        self.frame_index = 0

    def closeEvent(self, event) -> None:
        if self._job_running():
            answer = QMessageBox.question(
                self, tr("dlg.job_running_title"), tr("dlg.job_running_text"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.worker.cancel()
            self.worker.wait(5000)
        self._close_play_window()
        self._stop_decoder()
        event.accept()
