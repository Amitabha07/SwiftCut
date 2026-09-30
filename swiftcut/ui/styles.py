"""Dark theme: colour tokens, Qt palette and the application-wide stylesheet.

Everything visual lives here so the rest of the UI never hardcodes a colour.
"""

from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

# --------------------------------------------------------------------------- #
# Colour tokens
# --------------------------------------------------------------------------- #

COLORS = {
    "bg":          "#121419",
    "panel":       "#181b22",
    "elevated":    "#20242d",
    "raised":      "#272c36",
    "hover":       "#313742",
    "border":      "#2f3541",
    "border_soft": "#242932",
    "text":        "#e7eaf0",
    "text_dim":    "#98a1b3",
    "text_faint":  "#6b7486",
    "accent":      "#4da3ff",
    "accent_lite": "#62b0ff",
    "accent_dark": "#2f7fd6",
    "accent_soft": "#1d3450",
    "success":     "#2ee6a8",
    "warning":     "#ffb454",
    "danger":      "#ff6b6b",
    "term_green":  "#7ee787",
}

#: Palette used to tint timeline segments (cycled by segment index).
SEGMENT_COLORS = [
    "#4da3ff",
    "#2ee6a8",
    "#ffb454",
    "#c792ea",
    "#ff8fa3",
    "#63d2ff",
    "#a3e635",
    "#f6a6ff",
]

#: CJK faces are appended to every stack so Chinese renders as glyphs rather
#: than tofu boxes when the UI language is switched.
UI_FONTS = ('"Segoe UI", "Inter", "SF Pro Text", "Ubuntu", '
            '"Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", '
            '"Hiragino Sans GB", "Noto Sans CJK SC", "Source Han Sans SC", '
            'sans-serif')

MONO_FONTS = ('"JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", '
              '"Microsoft YaHei UI", "Noto Sans Mono CJK SC", monospace')


def qcolor(token: str) -> QColor:
    """Return a :class:`QColor` for a token name (or a raw ``#rrggbb`` string)."""
    return QColor(COLORS.get(token, token))


def segment_color(index: int) -> QColor:
    """Colour for the *index*-th timeline segment (cycles through the palette)."""
    return QColor(SEGMENT_COLORS[index % len(SEGMENT_COLORS)])


# --------------------------------------------------------------------------- #
# Stylesheet
# --------------------------------------------------------------------------- #

_QSS_TEMPLATE = """
* {
    font-family: %(ui_font)s;
    font-size: 13px;
}

QWidget {
    background-color: %(bg)s;
    color: %(text)s;
}

QMainWindow, QDialog {
    background-color: %(bg)s;
}

/* ------------------------------ Panels -------------------------------- */

QFrame#Panel {
    background-color: %(panel)s;
    border: 1px solid %(border_soft)s;
    border-radius: 10px;
}

QFrame#Card {
    background-color: %(elevated)s;
    border: 1px solid %(border)s;
    border-radius: 10px;
}

QLabel#Heading {
    font-size: 15px;
    font-weight: 600;
    color: %(text)s;
}

QLabel#SubHeading {
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1px;
    color: %(text_faint)s;
}

QLabel#Hint {
    color: %(text_dim)s;
}

QLabel#Timecode {
    font-family: %(mono)s;
    font-size: 14px;
    color: %(text)s;
    padding: 3px 10px;
    background-color: %(elevated)s;
    border: 1px solid %(border)s;
    border-radius: 6px;
}

QLabel#ValueTag {
    font-family: %(mono)s;
    color: %(accent)s;
    background-color: %(accent_soft)s;
    border-radius: 5px;
    padding: 1px 8px;
}

/* --------------------------- Collapsible box --------------------------- */

QToolButton#CardHeader {
    background-color: %(raised)s;
    border: none;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    padding: 9px 12px;
    font-weight: 600;
    text-align: left;
    color: %(text)s;
}

QToolButton#CardHeader:hover {
    background-color: %(hover)s;
}

QToolButton#CardHeader:checked {
    color: %(accent)s;
}

/* ------------------------------ Buttons -------------------------------- */

QPushButton {
    background-color: %(raised)s;
    border: 1px solid %(border)s;
    border-radius: 7px;
    padding: 7px 14px;
    color: %(text)s;
}

QPushButton:hover     { background-color: %(hover)s; border-color: #3c4453; }
QPushButton:pressed   { background-color: #1a1e26; }
QPushButton:disabled  { color: %(text_faint)s; background-color: #1d2028; border-color: %(border_soft)s; }
QPushButton:checked   { background-color: %(accent_soft)s; border-color: %(accent_dark)s; color: %(accent)s; }

QPushButton#Primary {
    background-color: %(accent)s;
    border: 1px solid %(accent)s;
    color: #08121d;
    font-weight: 600;
    padding: 10px 18px;
}
QPushButton#Primary:hover    { background-color: %(accent_lite)s; border-color: %(accent_lite)s; }
QPushButton#Primary:pressed  { background-color: %(accent_dark)s; }
QPushButton#Primary:disabled { background-color: #2a3442; border-color: #2a3442; color: %(text_faint)s; }

QPushButton#Danger {
    color: %(danger)s;
    border-color: #4a2b2f;
}
QPushButton#Danger:hover { background-color: #3a2226; }

QPushButton#Transport {
    min-width: 42px;
    padding: 7px 10px;
    font-size: 14px;
}

QPushButton#Preset {
    padding: 6px 2px;
    min-width: 36px;
}

/* ------------------------------- Inputs -------------------------------- */

QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {
    background-color: %(elevated)s;
    border: 1px solid %(border)s;
    border-radius: 7px;
    padding: 6px 9px;
    selection-background-color: %(accent_dark)s;
    color: %(text)s;
}

QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {
    border-color: %(accent_dark)s;
}

QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow {
    image: none;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid %(text_dim)s;
    margin-right: 8px;
}
QComboBox QAbstractItemView {
    background-color: %(elevated)s;
    border: 1px solid %(border)s;
    selection-background-color: %(accent_soft)s;
    outline: none;
}

QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {
    width: 14px; border: none; background: transparent;
}

QLineEdit#PathField {
    font-family: %(mono)s;
    font-size: 12px;
    color: %(text_dim)s;
}

/* ------------------------------- Sliders ------------------------------- */

QSlider::groove:horizontal {
    height: 4px;
    background: #2b303a;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: %(accent)s;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #eef2f8;
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 7px;
}
QSlider::handle:horizontal:hover { background: #ffffff; }
QSlider::handle:horizontal:disabled { background: #4a505c; }

/* ----------------------------- Checkboxes ------------------------------ */

QCheckBox, QRadioButton { spacing: 8px; }

QCheckBox::indicator, QRadioButton::indicator {
    width: 15px; height: 15px;
    border: 1px solid %(border)s;
    background: %(elevated)s;
}
QCheckBox::indicator { border-radius: 4px; }
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background: %(accent)s;
    border-color: %(accent)s;
}
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: %(accent_dark)s; }

/* -------------------------------- Tabs --------------------------------- */

QTabWidget::pane {
    border: 1px solid %(border)s;
    border-radius: 8px;
    top: -1px;
    background: %(panel)s;
}
QTabBar::tab {
    background: transparent;
    color: %(text_dim)s;
    padding: 7px 14px;
    border: 1px solid transparent;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}
QTabBar::tab:selected {
    color: %(text)s;
    background: %(panel)s;
    border-color: %(border)s;
    border-bottom-color: %(panel)s;
}
QTabBar::tab:hover:!selected { color: %(text)s; }

/* -------------------------------- Lists -------------------------------- */

QListWidget {
    background-color: %(elevated)s;
    border: 1px solid %(border)s;
    border-radius: 8px;
    padding: 4px;
    outline: none;
}
QListWidget::item { padding: 5px 7px; border-radius: 5px; }
QListWidget::item:selected { background: %(accent_soft)s; color: %(text)s; }
QListWidget::item:hover:!selected { background: #262b35; }

/* ------------------------------ Progress -------------------------------- */

QProgressBar {
    background-color: %(elevated)s;
    border: 1px solid %(border)s;
    border-radius: 7px;
    height: 14px;
    text-align: center;
    color: %(text_dim)s;
    font-size: 11px;
}
QProgressBar::chunk {
    border-radius: 6px;
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                      stop:0 %(accent_dark)s, stop:1 %(accent)s);
}

/* ---------------------------- Terminal log ------------------------------ */

QPlainTextEdit#Console {
    background-color: #0d0f13;
    border: 1px solid %(border_soft)s;
    border-radius: 8px;
    color: %(term_green)s;
    font-family: %(mono)s;
    font-size: 11px;
    padding: 6px 8px;
    selection-background-color: %(accent_dark)s;
}

/* ----------------------------- Scrollbars -------------------------------- */

QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #39404d;
    border-radius: 5px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover { background: #47505f; }
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #39404d;
    border-radius: 5px;
    min-width: 28px;
}
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QScrollArea { border: none; background: transparent; }

/* ----------------------------- Status bar -------------------------------- */

QStatusBar {
    background: %(panel)s;
    border-top: 1px solid %(border_soft)s;
    color: %(text_dim)s;
}
QStatusBar::item { border: none; }

QToolTip {
    background-color: %(raised)s;
    color: %(text)s;
    border: 1px solid %(border)s;
    border-radius: 6px;
    padding: 4px 7px;
}

QMenuBar { background: %(panel)s; }
QMenuBar::item:selected { background: %(raised)s; }
QMenu {
    background: %(elevated)s;
    border: 1px solid %(border)s;
    padding: 4px;
}
QMenu::item { padding: 6px 22px; border-radius: 5px; }
QMenu::item:selected { background: %(accent_soft)s; }
QMenu::separator { height: 1px; background: %(border)s; margin: 4px 8px; }

QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 6px; }
QSplitter::handle:vertical { height: 6px; }
"""

DARK_QSS = _QSS_TEMPLATE % {**COLORS, "mono": MONO_FONTS, "ui_font": UI_FONTS}


def apply_theme(app: QApplication) -> None:
    """Apply the Fusion style, a dark palette and the SwiftCut stylesheet."""
    app.setStyle("Fusion")

    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, qcolor("bg"))
    pal.setColor(QPalette.ColorRole.WindowText, qcolor("text"))
    pal.setColor(QPalette.ColorRole.Base, qcolor("elevated"))
    pal.setColor(QPalette.ColorRole.AlternateBase, qcolor("panel"))
    pal.setColor(QPalette.ColorRole.Text, qcolor("text"))
    pal.setColor(QPalette.ColorRole.Button, qcolor("raised"))
    pal.setColor(QPalette.ColorRole.ButtonText, qcolor("text"))
    pal.setColor(QPalette.ColorRole.Highlight, qcolor("accent"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#08121d"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, qcolor("raised"))
    pal.setColor(QPalette.ColorRole.ToolTipText, qcolor("text"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, qcolor("text_faint"))
    app.setPalette(pal)

    app.setStyleSheet(DARK_QSS)
