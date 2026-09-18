"""SwiftCut main window: three-zone workspace assembly and all wiring."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSlot
from PyQt6.QtGui import QAction, QDesktopServices, QImage, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox,
                             QDoubleSpinBox, QFileDialog, QFrame, QGridLayout,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMainWindow, QMessageBox,
                             QPlainTextEdit, QProgressBar, QPushButton,
                             QRadioButton, QScrollArea, QSizePolicy, QSpinBox,
                             QSplitter, QTabWidget, QVBoxLayout, QWidget)

from ..core.ffmpeg_engine import (AUDIO_MODES, IMAGE_EXTENSIONS, QUALITY_PRESETS,
                                  RESOLUTION_PRESETS, SPEED_PRESETS,
                                  VIDEO_EXTENSIONS, X264_PRESETS, ExportSettings,
                                  FFmpegNotFoundError, FFmpegWorker, ImageBatchWorker,
                                  ImageSettings, MediaInfo, build_export_plan,
                                  find_ffmpeg, find_ffprobe, ffmpeg_version,
                                  pick_video_encoder,
                                  format_frame_stamp, format_size, format_timecode,
                                  probe_media, sanitize_stem)
from ..core.frame_reader import DecoderThread
from .styles import COLORS
from .timeline import TimelineWidget
from .widgets import CollapsibleBox, SliderRow, VideoCanvas, section_label, separator

APP_NAME = "SwiftCut"
SIDEBAR_WIDTH = 384

#: Bounds of the speed multiplier, shared by the slider, the spin box and the
#: preview. Both the preview and the export honour whatever is set here.
MIN_SPEED = 0.1
MAX_SPEED = 20.0

AUDIO_MODE_LABELS = [
    ("Resample (keep pitch)", "resample"),
    ("Mute audio", "mute"),
    ("Shift pitch with speed", "drop_pitch"),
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

        self.ffmpeg_path = find_ffmpeg()
        self.ffprobe_path = find_ffprobe()
        # Resolved against the real FFmpeg build in _startup_checks().
        self.video_encoder = "libx264"

        self._build_ui()
        self._build_menu()
        self._build_shortcuts()
        # Populate the estimate labels straight away, so the cards do not show
        # empty placeholder strips before the first clip is opened.
        self._update_estimates()
        self._refresh_controls()

        QTimer.singleShot(0, self._startup_checks)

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

        self.open_button = QPushButton("  Open Video")
        self.open_button.setObjectName("Primary")
        self.open_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_button.clicked.connect(self.open_video_dialog)

        self.file_label = QLabel("No file loaded")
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

        row.addWidget(self.open_button)
        row.addLayout(info_column, 1)
        row.addWidget(self.ffmpeg_badge)
        return row

    def _build_transport_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)

        def transport(text: str, tooltip: str, slot) -> QPushButton:
            button = QPushButton(text)
            button.setObjectName("Transport")
            button.setToolTip(tooltip)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(slot)
            return button

        self.btn_first = transport("|<", "Jump to first frame (Home)",
                                   lambda: self.seek_frame(0))
        self.btn_prev = transport("< 1f", "Step back one frame (Left Arrow)",
                                  lambda: self.step_frames(-1))
        self.btn_play = transport("Play", "Play / Pause (Space)", self.toggle_playback)
        self.btn_next = transport("1f >", "Step forward one frame (Right Arrow)",
                                  lambda: self.step_frames(1))
        self.btn_last = transport(">|", "Jump to last frame (End)",
                                  lambda: self.seek_frame(self.frame_count - 1))

        self.timecode = QLabel("00:00:00.000 / 00:00:00.000")
        self.timecode.setObjectName("Timecode")

        self.frame_label = QLabel("frame 0 / 0")
        self.frame_label.setObjectName("Hint")

        self.btn_snapshot = QPushButton("  Save Frame")
        self.btn_snapshot.setToolTip("Export the displayed frame as PNG/JPG (S)")
        self.btn_snapshot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_snapshot.clicked.connect(self.save_current_frame)

        self.snapshot_format = QComboBox()
        self.snapshot_format.addItems(["PNG (lossless)", "JPG (quality 95)"])
        self.snapshot_format.setFixedWidth(130)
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
        header.addWidget(section_label("Segments"))
        self.segment_summary = QLabel("no segments - the whole clip will be exported")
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

        def make(text: str, tooltip: str, slot, object_name: str = "") -> QPushButton:
            button = QPushButton(text)
            if object_name:
                button.setObjectName(object_name)
            button.setToolTip(tooltip)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(slot)
            return button

        self.btn_add_segment = make("+ Add Segment at Playhead",
                                    "Add a 5 s segment starting at the playhead (A)",
                                    self.add_segment)
        self.btn_set_in = make("Set In", "Trim the selected segment's start to the playhead (I)",
                               lambda: self.set_segment_edge("in"))
        self.btn_set_out = make("Set Out", "Trim the selected segment's end to the playhead (O)",
                                lambda: self.set_segment_edge("out"))
        self.btn_del_segment = make("Delete Selected", "Remove the selected segment (Del)",
                                    self.delete_segment, "Danger")
        self.btn_clear_segments = make("Clear All", "Remove every segment",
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

        scroll.setWidget(holder)
        return scroll

    def _card_speed(self) -> CollapsibleBox:
        card = CollapsibleBox("Speed Multiplier")
        body = card.body()

        presets = QHBoxLayout()
        presets.setSpacing(5)
        self.speed_group = QButtonGroup(self)
        self.speed_group.setExclusive(True)
        for label, value in SPEED_PRESETS:
            button = QPushButton(label)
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
        caption = QLabel("Custom")
        caption.setObjectName("Hint")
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

        self.speed_slider = SliderRow("Playback rate", int(MIN_SPEED * 100),
                                      int(MAX_SPEED * 100), 100, "x",
                                      formatter=lambda v: f"{v / 100:.2f}x")
        self.speed_slider.slider.setToolTip(
            f"{MIN_SPEED:g}x to {MAX_SPEED:g}x - drives both the preview and the export")
        self.speed_slider.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.speed_slider.valueChanged.connect(self._on_speed_slider)
        body.addWidget(self.speed_slider)

        body.addWidget(separator())
        body.addWidget(section_label("Audio"))
        self.audio_combo = QComboBox()
        for label, _mode in AUDIO_MODE_LABELS:
            self.audio_combo.addItem(label)
        self.audio_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.audio_combo.setMinimumContentsLength(12)
        self.audio_combo.setToolTip(
            "Resample keeps voices natural at any speed (atempo).\n"
            "Shift pitch gives the classic sped-up chipmunk effect.")
        body.addWidget(self.audio_combo)

        self.speed_note = QLabel("")
        self.speed_note.setObjectName("Hint")
        self.speed_note.setWordWrap(True)
        body.addWidget(self.speed_note)
        return card

    def _card_quality(self) -> CollapsibleBox:
        card = CollapsibleBox("Compression & Quality")
        tabs = QTabWidget()
        tabs.addTab(self._tab_video_quality(), "Video")
        tabs.addTab(self._tab_image_batch(), "Images")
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

        resolution_label = QLabel("Resolution")
        resolution_label.setObjectName("Hint")
        self.resolution_combo = QComboBox()
        for label, _height in RESOLUTION_PRESETS:
            self.resolution_combo.addItem(label)
        self.resolution_combo.currentIndexChanged.connect(self._update_estimates)

        balance_label = QLabel("Balance")
        balance_label.setObjectName("Hint")
        self.quality_combo = QComboBox()
        self.quality_combo.addItems(list(QUALITY_PRESETS.keys()))
        self.quality_combo.setCurrentText("Balanced")
        self.quality_combo.currentTextChanged.connect(self._on_quality_preset)

        preset_label = QLabel("Encoder")
        preset_label.setObjectName("Hint")
        self.x264_combo = QComboBox()
        self.x264_combo.addItems(X264_PRESETS)
        self.x264_combo.setCurrentText("medium")
        self.x264_combo.currentTextChanged.connect(
            lambda _: self.quality_combo.setCurrentText("Custom"))

        grid.addWidget(resolution_label, 0, 0)
        grid.addWidget(self.resolution_combo, 0, 1)
        grid.addWidget(balance_label, 1, 0)
        grid.addWidget(self.quality_combo, 1, 1)
        grid.addWidget(preset_label, 2, 0)
        grid.addWidget(self.x264_combo, 2, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        self.crf_slider = SliderRow("CRF quality  (lower = better)", 18, 32, 23)
        self.crf_slider.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.crf_slider.valueChanged.connect(self._on_crf_changed)
        layout.addWidget(self.crf_slider)

        self.quality_note = QLabel(QUALITY_PRESETS["Balanced"][2])
        self.quality_note.setObjectName("Hint")
        self.quality_note.setWordWrap(True)
        layout.addWidget(self.quality_note)
        layout.addStretch(1)
        return page

    def _tab_image_batch(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 12, 10, 12)
        layout.setSpacing(9)

        self.image_list = QListWidget()
        self.image_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.image_list.setMinimumHeight(96)
        self.image_list.setToolTip("Drop PNG / JPG / WebP files anywhere in the window")
        layout.addWidget(self.image_list)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        add = QPushButton("Add Images")
        add.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        add.clicked.connect(self.add_images_dialog)
        remove = QPushButton("Remove")
        remove.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        remove.clicked.connect(self.remove_selected_images)
        clear = QPushButton("Clear")
        clear.setObjectName("Danger")
        clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        clear.clicked.connect(self.image_list.clear)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addWidget(clear)
        layout.addLayout(buttons)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        format_label = QLabel("Convert to")
        format_label.setObjectName("Hint")
        self.image_format = QComboBox()
        self.image_format.addItems(["Keep original", "WebP", "JPEG", "PNG"])
        self.image_format.setCurrentText("WebP")

        width_label = QLabel("Max width")
        width_label.setObjectName("Hint")
        self.image_width = QSpinBox()
        self.image_width.setRange(0, 16000)
        self.image_width.setSingleStep(100)
        self.image_width.setValue(0)
        self.image_width.setSpecialValueText("Original")
        self.image_width.setSuffix(" px")

        grid.addWidget(format_label, 0, 0)
        grid.addWidget(self.image_format, 0, 1)
        grid.addWidget(width_label, 1, 0)
        grid.addWidget(self.image_width, 1, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        self.image_quality = SliderRow("Target quality", 1, 100, 80, "%")
        self.image_quality.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self.image_quality)

        self.image_strip = QCheckBox("Strip metadata (EXIF, ICC)")
        self.image_strip.setChecked(True)
        layout.addWidget(self.image_strip)

        note = QLabel("PNG is lossless, so quality drives palette quantisation there; "
                      "JPEG and WebP use it as the encoder quality.")
        note.setObjectName("Hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.btn_compress_images = QPushButton("Compress Images")
        self.btn_compress_images.setObjectName("Primary")
        self.btn_compress_images.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_compress_images.clicked.connect(self.start_image_batch)
        layout.addWidget(self.btn_compress_images)
        layout.addStretch(1)
        return page

    def _card_export_mode(self) -> CollapsibleBox:
        card = CollapsibleBox("Export Mode")
        body = card.body()

        self.radio_separate = QRadioButton("Separate file per segment")
        self.radio_separate.setChecked(True)
        self.radio_separate.setToolTip("clip_01.mp4, clip_02.mp4, ...")
        self.radio_merged = QRadioButton("Stitch segments into one file")
        self.radio_merged.setToolTip(
            "Each segment is encoded, then concatenated losslessly.")
        for radio in (self.radio_separate, self.radio_merged):
            radio.toggled.connect(self._update_estimates)
            body.addWidget(radio)

        body.addWidget(separator())
        container_row = QHBoxLayout()
        container_label = QLabel("Container")
        container_label.setObjectName("Hint")
        self.container_combo = QComboBox()
        self.container_combo.addItems([".mp4", ".mkv", ".mov"])
        self.container_combo.setFixedWidth(110)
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
        card = CollapsibleBox("Output")
        body = card.body()

        body.addWidget(section_label("Destination folder"))
        row = QHBoxLayout()
        row.setSpacing(6)
        self.output_field = QLineEdit()
        self.output_field.setObjectName("PathField")
        self.output_field.setReadOnly(True)
        self.output_field.setPlaceholderText("Choose an output folder...")
        browse = QPushButton("Browse")
        browse.setFixedWidth(84)
        browse.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        browse.clicked.connect(self.choose_output_dir)
        row.addWidget(self.output_field, 1)
        row.addWidget(browse)
        body.addLayout(row)

        self.btn_export = QPushButton("Export Video")
        self.btn_export.setObjectName("Primary")
        self.btn_export.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_export.clicked.connect(self.start_export)
        body.addWidget(self.btn_export)

        self.btn_reveal = QPushButton("Open Output Folder")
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
        header.addWidget(section_label("Process Log"))
        header.addStretch(1)
        clear = QPushButton("Clear")
        clear.setFixedWidth(70)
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
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("Hint")

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedWidth(260)
        self.progress.setFormat("%p%")

        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("Danger")
        self.btn_cancel.setFixedWidth(84)
        self.btn_cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_job)

        bar.addWidget(self.status_label, 1)
        bar.addPermanentWidget(self.progress)
        bar.addPermanentWidget(self.btn_cancel)

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        open_action = QAction("&Open Video...", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self.open_video_dialog)
        file_menu.addAction(open_action)

        images_action = QAction("Add &Images...", self)
        images_action.triggered.connect(self.add_images_dialog)
        file_menu.addAction(images_action)

        file_menu.addSeparator()

        output_action = QAction("Set Output &Folder...", self)
        output_action.triggered.connect(self.choose_output_dir)
        file_menu.addAction(output_action)

        export_action = QAction("&Export", self)
        export_action.setShortcut(QKeySequence("Ctrl+E"))
        export_action.triggered.connect(self.start_export)
        file_menu.addAction(export_action)

        file_menu.addSeparator()
        quit_action = QAction("&Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        help_menu = self.menuBar().addMenu("&Help")
        shortcuts_action = QAction("Keyboard &Shortcuts", self)
        shortcuts_action.triggered.connect(self._show_shortcuts)
        help_menu.addAction(shortcuts_action)
        about_action = QAction(f"&About {APP_NAME}", self)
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
        self.log(f"{APP_NAME} ready.")
        if self.ffmpeg_path:
            self.ffmpeg_badge.setText(f"FFmpeg  {ffmpeg_version(self.ffmpeg_path)}")
            self.ffmpeg_badge.setStyleSheet(f"color: {COLORS['success']};")
            self.log(f"Using {self.ffmpeg_path}")
            self.video_encoder = pick_video_encoder(self.ffmpeg_path)
            if self.video_encoder != "libx264":
                self.log(f"! This FFmpeg build has no libx264; falling back to "
                         f"'{self.video_encoder}'.")
                self.log("  CRF is mapped onto -q:v and the encoder preset is ignored.")
                self.quality_note.setText(
                    f"This FFmpeg build has no libx264 - encoding with "
                    f"{self.video_encoder} and mapping CRF onto -q:v. Install a "
                    f"full FFmpeg build for better compression.")
                self.x264_combo.setEnabled(False)
            else:
                self.log(f"Video encoder: {self.video_encoder}")
        else:
            self.ffmpeg_badge.setText("FFmpeg  not found")
            self.ffmpeg_badge.setStyleSheet(f"color: {COLORS['danger']};")
            self.log("! FFmpeg was not found - exporting is disabled.")
            self._warn_missing_ffmpeg()
        self._refresh_controls()

    def _warn_missing_ffmpeg(self) -> None:
        error = FFmpegNotFoundError("ffmpeg")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("FFmpeg not found")
        box.setText("SwiftCut needs FFmpeg to export video.")
        box.setInformativeText(
            f"{error.hint}\n\n"
            "You can still open clips, step through frames and save snapshots "
            "without it.")
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    # ================================================================== #
    # File handling
    # ================================================================== #

    def open_video_dialog(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXTENSIONS))
        path, _ = QFileDialog.getOpenFileName(
            self, "Open video", str(self.output_dir or Path.home()),
            f"Video files ({patterns});;All files (*.*)")
        if path:
            self.open_video(Path(path))

    def open_video(self, path: Path) -> None:
        """Load *path* into the preview and reset the timeline."""
        if not path.exists():
            self._error("File not found", f"{path} does not exist.")
            return
        if self._job_running():
            self._error("Busy", "Wait for the current job to finish first.")
            return

        self._stop_decoder()
        self.current_image = None
        self.canvas.clear()
        self.canvas.set_placeholder("Loading...", path.name)

        info: Optional[MediaInfo] = None
        if self.ffprobe_path:
            try:
                info = probe_media(path, self.ffprobe_path)
            except Exception as exc:
                self.log(f"! ffprobe: {exc}")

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

        self.log(f"Opened {path}")
        if info:
            self.log(f"  {info.summary()}  ({format_size(info.size_bytes)})")

    def _handle_dropped_files(self, paths: List[Path]) -> None:
        videos = [p for p in paths if p.suffix.lower() in VIDEO_EXTENSIONS]
        images = [p for p in paths if p.suffix.lower() in IMAGE_EXTENSIONS]
        if videos:
            self.open_video(videos[0])
            if len(videos) > 1:
                self.log(f"! Only the first of {len(videos)} videos was opened.")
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
        self.media_label.setText(
            f"{width}x{height}  -  {fps:.3f} fps  -  {frame_count} frames  -  "
            f"{format_timecode(duration, True)}")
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
        self.log(f"! Decoder: {message}")
        self.canvas.set_placeholder("Could not open this file", message)
        self._error("Playback error", message)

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
        self.frame_label.setText(f"frame {self.frame_index} / {max(0, self.frame_count - 1)}")

    # ================================================================== #
    # Snapshots
    # ================================================================== #

    def save_current_frame(self) -> None:
        if self.current_image is None or self.media is None:
            self._error("No frame", "Open a video and pause on a frame first.")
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
            self.log(f"Saved frame {self.frame_index} -> {target.name} "
                     f"({format_size(size)})")
            self.status_label.setText(f"Saved {target.name}")
        else:
            self._error("Snapshot failed", f"Could not write {target}")

    # ================================================================== #
    # Segments
    # ================================================================== #

    def add_segment(self) -> None:
        if self.timeline.duration <= 0:
            return
        index = self.timeline.add_segment()
        if index >= 0:
            self.log(f"Added segment #{index + 1}")

    def delete_segment(self) -> None:
        if self.timeline.remove_selected():
            self.log("Deleted segment")

    def clear_segments(self) -> None:
        if not self.timeline.segments():
            return
        self.timeline.clear_segments()
        self.log("Cleared all segments")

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
            self.btn_play.setText("Pause")
        else:
            self.btn_play.setText("Play" if abs(speed - 1.0) < 1e-6
                                  else f"Play {speed:g}x")
        self.btn_play.setToolTip(
            f"Play / Pause (Space) - previews at the Speed Multiplier rate "
            f"({speed:g}x)")

    def _sync_speed_presets(self, speed: float) -> None:
        self.speed_group.setExclusive(False)
        for button, (_label, value) in zip(self.speed_group.buttons(), SPEED_PRESETS):
            button.setChecked(abs(value - speed) < 1e-6)
        self.speed_group.setExclusive(True)

    def _on_quality_preset(self, name: str) -> None:
        crf, preset, note = QUALITY_PRESETS.get(name, QUALITY_PRESETS["Balanced"])
        self.quality_note.setText(note)
        if name == "Custom":
            return
        self.crf_slider.slider.blockSignals(True)
        self.crf_slider.setValue(max(18, min(32, crf)))
        self.crf_slider.slider.blockSignals(False)
        self.x264_combo.blockSignals(True)
        self.x264_combo.setCurrentText(preset)
        self.x264_combo.blockSignals(False)
        self._update_estimates()

    def _on_crf_changed(self, _value: int) -> None:
        if self.quality_combo.currentText() != "Custom":
            self.quality_combo.blockSignals(True)
            self.quality_combo.setCurrentText("Custom")
            self.quality_combo.blockSignals(False)
            self.quality_note.setText(QUALITY_PRESETS["Custom"][2])
        self._update_estimates()

    def current_settings(self) -> ExportSettings:
        """Read the sidebar into an :class:`ExportSettings`."""
        height = RESOLUTION_PRESETS[self.resolution_combo.currentIndex()][1]
        audio_mode = AUDIO_MODE_LABELS[self.audio_combo.currentIndex()][1]
        return ExportSettings(
            speed=float(self.speed_spin.value()),
            audio_mode=audio_mode if audio_mode in AUDIO_MODES else "resample",
            scale_height=int(height),
            crf=self.crf_slider.value(),
            preset=self.x264_combo.currentText(),
            video_codec=self.video_encoder,
            container=self.container_combo.currentText(),
        )

    def _update_estimates(self) -> None:
        speed = float(self.speed_spin.value())
        segments = self.timeline.segments()
        source = (sum(s.duration for s in segments) if segments
                  else self.timeline.duration)
        output = source / speed if speed else source

        if segments:
            self.segment_summary.setText(
                f"{len(segments)} segment(s)  -  {format_timecode(source, True)} selected")
        else:
            self.segment_summary.setText(
                "no segments - the whole clip will be exported")

        if self.timeline.duration > 0:
            self.speed_note.setText(
                f"Preview and export both run at {speed:g}x - "
                f"output duration {format_timecode(output, True)}.")
        else:
            self.speed_note.setText(
                "Drives both the preview and the export. Open a clip to see the "
                "resulting duration.")

        if not segments:
            self.export_note.setText("One file covering the whole clip.")
        elif self.radio_merged.isChecked():
            self.export_note.setText(
                f"1 file, {len(segments)} segment(s) stitched together "
                f"({format_timecode(output, True)}).")
        else:
            self.export_note.setText(
                f"{len(segments)} file(s): clip_01 ... clip_{len(segments):02d}.")

    def _refresh_controls(self) -> None:
        has_video = self.frame_count > 0 and self.decoder is not None
        busy = self._job_running()
        has_segment = 0 <= self.timeline.selected_index < len(self.timeline.segments())

        for widget in (self.btn_first, self.btn_prev, self.btn_play, self.btn_next,
                       self.btn_last, self.btn_snapshot, self.btn_add_segment):
            widget.setEnabled(has_video and not busy)

        self.btn_set_in.setEnabled(has_video and not busy)
        self.btn_set_out.setEnabled(has_video and not busy)
        self.btn_del_segment.setEnabled(has_segment and not busy)
        self.btn_clear_segments.setEnabled(bool(self.timeline.segments()) and not busy)
        self.btn_export.setEnabled(has_video and not busy and bool(self.ffmpeg_path))
        self.btn_compress_images.setEnabled(self.image_list.count() > 0 and not busy)
        self.open_button.setEnabled(not busy)
        self.btn_cancel.setEnabled(busy)

        if not self.ffmpeg_path:
            self.btn_export.setToolTip("FFmpeg is required to export video.")
        else:
            self.btn_export.setToolTip("Encode the current selection (Ctrl+E)")

    # ================================================================== #
    # Output folder
    # ================================================================== #

    def choose_output_dir(self) -> None:
        start = str(self.output_dir or (self.media.path.parent if self.media
                                        else Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Choose output folder", start)
        if folder:
            self.output_dir = Path(folder)
            self.output_field.setText(folder)
            self.log(f"Output folder: {folder}")

    def _ensure_output_dir(self) -> Optional[Path]:
        if self.output_dir and self.output_dir.is_dir():
            return self.output_dir
        self.choose_output_dir()
        if self.output_dir and self.output_dir.is_dir():
            return self.output_dir
        self._error("No output folder", "Choose a destination folder first.")
        return None

    def reveal_output_dir(self) -> None:
        if not (self.output_dir and self.output_dir.is_dir()):
            self._error("No output folder", "Choose a destination folder first.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output_dir)))

    # ================================================================== #
    # Images
    # ================================================================== #

    def add_images_dialog(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(IMAGE_EXTENSIONS))
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add images", str(self.output_dir or Path.home()),
            f"Images ({patterns});;All files (*.*)")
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
            self.log(f"Added {added} image(s) to the batch queue")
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
            self._error("No images", "Add some images to the batch first.")
            return
        folder = self._ensure_output_dir()
        if folder is None:
            return

        settings = ImageSettings(
            output_format=self.image_format.currentText(),
            quality=self.image_quality.value(),
            max_width=self.image_width.value(),
            strip_metadata=self.image_strip.isChecked(),
        )
        self.log(f"Compressing {len(files)} image(s) -> {folder}")
        worker = ImageBatchWorker(files, folder, settings, self)
        self._start_worker(worker, f"Compressing {len(files)} image(s)")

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
            self._error("Nothing to export", "Open a video first.")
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
            self._error("Could not build the export", f"{type(exc).__name__}: {exc}")
            return

        if not tasks:
            self._error("Nothing to export", "No segments and no source duration.")
            return

        plan = (f"{len(ranges)} segment(s), "
                f"{'merged' if merge else 'separate files'}") if ranges else "whole clip"
        self.log(f"Export: {plan} at {settings.speed:g}x, CRF {settings.crf}, "
                 f"{settings.preset}"
                 + (f", scaled to {settings.scale_height}p" if settings.scale_height else ""))

        worker = FFmpegWorker(tasks, self.ffmpeg_path, self)
        self._start_worker(worker, f"Exporting ({len(tasks)} task(s))")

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
            f"Wrote {Path(path).name}"))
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
                self._error("Job failed", message)
        self.worker = None
        self._refresh_controls()

    def cancel_job(self) -> None:
        if self._job_running():
            self.log("Cancelling...")
            self.status_label.setText("Cancelling...")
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
            self, f"About {APP_NAME}",
            f"<b>{APP_NAME}</b><br>"
            "A fast, native desktop workbench for trimming, speeding up and "
            "compressing video and images.<br><br>"
            "Built with PyQt6, OpenCV and FFmpeg.<br>"
            f"FFmpeg: {ffmpeg_version(self.ffmpeg_path) if self.ffmpeg_path else 'not found'}"
            f"<br>Python: {sys.version.split()[0]}")

    def _show_shortcuts(self) -> None:
        QMessageBox.information(
            self, "Keyboard shortcuts",
            "<table cellpadding=4>"
            "<tr><td><b>Space</b></td><td>Play / Pause</td></tr>"
            "<tr><td><b>Left / Right</b></td><td>Step one frame</td></tr>"
            "<tr><td><b>Shift + Left/Right</b></td><td>Step 10 frames</td></tr>"
            "<tr><td><b>Ctrl + Left/Right</b></td><td>Step one second</td></tr>"
            "<tr><td><b>Home / End</b></td><td>First / last frame</td></tr>"
            "<tr><td><b>S</b></td><td>Save the displayed frame</td></tr>"
            "<tr><td><b>A</b></td><td>Add a segment at the playhead</td></tr>"
            "<tr><td><b>I / O</b></td><td>Set the selected segment's in / out</td></tr>"
            "<tr><td><b>Delete</b></td><td>Delete the selected segment</td></tr>"
            "<tr><td><b>Ctrl + O</b></td><td>Open a video</td></tr>"
            "<tr><td><b>Ctrl + E</b></td><td>Export</td></tr>"
            "</table>")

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
                self, "Job running",
                "An export is still running. Cancel it and quit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.worker.cancel()
            self.worker.wait(5000)
        self._stop_decoder()
        event.accept()
