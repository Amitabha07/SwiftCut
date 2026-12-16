"""Play Mode configuration, shortcut parsing and press-and-hold speed state.

Kept separate from Qt widgets so the shortcut matching, validation,
serialisation and hold-speed state machine can be unit-tested headless.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtGui import QKeySequence

DEFAULT_JUMP_SECONDS = 5.0
MIN_JUMP_SECONDS = 0.5
MAX_JUMP_SECONDS = 300.0

DEFAULT_PLAY_SPEED = 1.0
MIN_PLAY_SPEED = 0.1
MAX_PLAY_SPEED = 20.0

DEFAULT_VOLUME = 1.0

#: Preset choices shown in the Play Mode speed menu.
PLAY_SPEED_PRESETS: Tuple[float, ...] = (
    0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0,
)

#: Modifier mask considered when matching keyboard shortcuts (ignores Keypad,
#: GroupSwitch, etc. so numpad digits match regular digits naturally).
_MODIFIER_MASK = (
    Qt.KeyboardModifier.ControlModifier
    | Qt.KeyboardModifier.ShiftModifier
    | Qt.KeyboardModifier.AltModifier
    | Qt.KeyboardModifier.MetaModifier
)

#: Maps a released modifier key to the flag it removes.
_MODIFIER_KEY_TO_FLAG: Dict[int, Qt.KeyboardModifier] = {
    int(Qt.Key.Key_Control): Qt.KeyboardModifier.ControlModifier,
    int(Qt.Key.Key_Shift): Qt.KeyboardModifier.ShiftModifier,
    int(Qt.Key.Key_Alt): Qt.KeyboardModifier.AltModifier,
    int(Qt.Key.Key_Meta): Qt.KeyboardModifier.MetaModifier,
}

#: Keys reserved by Play Mode's built-in navigation and controls.
RESERVED_SHORTCUTS = frozenset({
    "Space", "Left", "Right", "Up", "Down", "M", "F", "Esc",
})

_SETTINGS_ORG = "SwiftCut"
_SETTINGS_APP = "SwiftCut"
_KEY_JUMP_SECONDS = "play_mode/jump_seconds"
_KEY_SPEED_SHORTCUTS = "play_mode/speed_shortcuts"
_KEY_VOLUME = "play_mode/volume"


@dataclass(frozen=True)
class SpeedShortcut:
    """One press-and-hold keyboard shortcut that plays at *speed* while held."""

    key: str          # Portable QKeySequence string, e.g. "2" or "Shift+D"
    speed: float      # Playback rate multiplier, e.g. 2.0


#: Default hold-to-speed shortcuts shipped out of the box.
DEFAULT_SPEED_SHORTCUTS: Tuple[SpeedShortcut, ...] = (
    SpeedShortcut("0", 0.5),
    SpeedShortcut("1", 1.5),
    SpeedShortcut("2", 2.0),
    SpeedShortcut("3", 3.0),
    SpeedShortcut("4", 4.0),
)


@dataclass
class PlayConfig:
    """Persisted Play Mode settings."""

    jump_seconds: float = DEFAULT_JUMP_SECONDS
    speed_shortcuts: List[SpeedShortcut] = None  # type: ignore[assignment]
    volume: float = DEFAULT_VOLUME

    def __post_init__(self) -> None:
        self.jump_seconds = clamp_jump_seconds(self.jump_seconds)
        self.volume = max(0.0, min(1.0, float(self.volume)))
        if self.speed_shortcuts is None:
            self.speed_shortcuts = list(DEFAULT_SPEED_SHORTCUTS)
        else:
            cleaned: List[SpeedShortcut] = []
            for item in self.speed_shortcuts:
                norm = normalize_shortcut(item.key)
                if norm:
                    cleaned.append(SpeedShortcut(norm, clamp_play_speed(item.speed)))
            self.speed_shortcuts = cleaned

    def copy(self) -> "PlayConfig":
        return PlayConfig(
            jump_seconds=self.jump_seconds,
            speed_shortcuts=list(self.speed_shortcuts),
            volume=self.volume,
        )


def clamp_jump_seconds(value: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return DEFAULT_JUMP_SECONDS
    return max(MIN_JUMP_SECONDS, min(MAX_JUMP_SECONDS, round(num, 2)))


def clamp_play_speed(value: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return DEFAULT_PLAY_SPEED
    return max(MIN_PLAY_SPEED, min(MAX_PLAY_SPEED, round(num, 2)))


def format_speed(speed: float) -> str:
    """Format a speed multiplier cleanly, e.g. ``1.5`` -> ``1.5x``, ``2.0`` -> ``2x``."""
    return f"{float(speed):g}x"


def format_seconds(seconds: float) -> str:
    """Format a jump duration cleanly, e.g. ``5.0`` -> ``5s``, ``2.5`` -> ``2.5s``."""
    return f"{float(seconds):g}s"


def compute_jump_target(current_ms: int, delta_seconds: float,
                        duration_ms: int) -> int:
    """Return a clamped millisecond seek target after jumping *delta_seconds*."""
    target = int(round(current_ms + float(delta_seconds) * 1000.0))
    if duration_ms > 0:
        return max(0, min(int(duration_ms), target))
    return max(0, target)


# --------------------------------------------------------------------------- #
# Shortcut parsing & validation
# --------------------------------------------------------------------------- #


def normalize_shortcut(text: str) -> str:
    """Return the canonical single-chord portable string, or ``''`` if invalid."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    seq = QKeySequence(raw)
    if seq.count() == 0:
        return ""
    # Only single-key chords can be pressed and held; drop extra chords.
    single = QKeySequence(seq[0])
    portable = single.toString(QKeySequence.SequenceFormat.PortableText).strip()
    return portable


def parse_shortcut(text: str) -> Optional[Tuple[int, Qt.KeyboardModifier]]:
    """Parse a portable shortcut string into ``(qt_key_int, modifiers)``."""
    norm = normalize_shortcut(text)
    if not norm:
        return None
    seq = QKeySequence(norm)
    if seq.count() == 0:
        return None
    combo = seq[0]
    key = int(combo.key())
    if key in (0, int(Qt.Key.Key_unknown)):
        return None
    mods = combo.keyboardModifiers() & _MODIFIER_MASK
    return key, mods


def normalize_event_modifiers(modifiers: Qt.KeyboardModifier) -> Qt.KeyboardModifier:
    """Strip irrelevant flags (like KeypadModifier) from an event's modifiers."""
    return modifiers & _MODIFIER_MASK


def validate_shortcuts(
    shortcuts: Sequence[SpeedShortcut],
) -> Tuple[List[SpeedShortcut], List[Tuple[str, str]]]:
    """Validate user-edited speed shortcuts.

    Returns ``(valid_shortcuts, errors)`` where each error is
    ``(reason_code, detail)`` with ``reason_code`` in
    ``{"empty", "reserved", "duplicate"}``.
    """
    valid: List[SpeedShortcut] = []
    errors: List[Tuple[str, str]] = []
    seen: set[str] = set()

    for item in shortcuts:
        norm = normalize_shortcut(item.key)
        if not norm:
            errors.append(("empty", format_speed(item.speed)))
            continue
        if norm in RESERVED_SHORTCUTS:
            errors.append(("reserved", norm))
            continue
        if norm in seen:
            errors.append(("duplicate", norm))
            continue
        seen.add(norm)
        valid.append(SpeedShortcut(norm, clamp_play_speed(item.speed)))

    return valid, errors


# --------------------------------------------------------------------------- #
# Press-and-hold speed state machine
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _ActiveHold:
    key: int
    mods: Qt.KeyboardModifier
    speed: float
    label: str
    scan_code: int = 0


class HoldSpeedController:
    """Tracks base playback speed and currently-held speed shortcuts.

    While one or more configured speed shortcuts are held down,
    :attr:`effective_speed` returns the most recently pressed shortcut's speed.
    As soon as all speed shortcuts are released (or :meth:`release_all` is
    called on focus loss), :attr:`effective_speed` returns :attr:`base_speed`.
    """

    def __init__(self, shortcuts: Sequence[SpeedShortcut] = DEFAULT_SPEED_SHORTCUTS,
                 base_speed: float = DEFAULT_PLAY_SPEED) -> None:
        self._base_speed = clamp_play_speed(base_speed)
        self._bindings: Dict[Tuple[int, Qt.KeyboardModifier], Tuple[float, str]] = {}
        self._held: List[_ActiveHold] = []
        self._hold_started_playback = False
        self.set_shortcuts(shortcuts)

    # -- configuration ----------------------------------------------------- #

    def set_shortcuts(self, shortcuts: Sequence[SpeedShortcut]) -> None:
        """Replace active bindings and clear any in-progress holds."""
        self._bindings.clear()
        self._held.clear()
        self._hold_started_playback = False
        for item in shortcuts:
            parsed = parse_shortcut(item.key)
            if parsed is not None:
                norm = normalize_shortcut(item.key)
                self._bindings[parsed] = (clamp_play_speed(item.speed), norm)

    @property
    def base_speed(self) -> float:
        return self._base_speed

    def set_base_speed(self, speed: float) -> float:
        """Update the normal playback speed; returns the current effective speed."""
        self._base_speed = clamp_play_speed(speed)
        return self.effective_speed

    @property
    def is_holding(self) -> bool:
        return bool(self._held)

    @property
    def active_shortcut_label(self) -> str:
        return self._held[-1].label if self._held else ""

    @property
    def effective_speed(self) -> float:
        return self._held[-1].speed if self._held else self._base_speed

    @property
    def hold_started_playback(self) -> bool:
        """True if pressing a hold shortcut auto-started playback from paused."""
        return self._hold_started_playback

    def clear_hold_started_playback(self) -> None:
        """Called if the user manually toggles play/pause while holding."""
        self._hold_started_playback = False

    # -- key events -------------------------------------------------------- #

    def handle_key_press(
        self,
        key: int,
        modifiers: Qt.KeyboardModifier,
        *,
        is_auto_repeat: bool = False,
        scan_code: int = 0,
        was_playing: bool = True,
    ) -> Tuple[bool, Optional[float], bool]:
        """Process a key-press event.

        Returns ``(matched, new_speed, should_start_playing)``:
        * ``matched`` is True when the key belongs to a speed shortcut (including
          auto-repeats of a held shortcut, so callers swallow them).
        * ``new_speed`` is the updated effective speed if it changed, else None.
        * ``should_start_playing`` is True when holding from a paused state should
          temporarily play until release.
        """
        key_int = int(key)
        mods = normalize_event_modifiers(modifiers)
        binding = self._bindings.get((key_int, mods))

        if binding is None:
            # Auto-repeat of an already-held key whose modifier state shifted.
            if is_auto_repeat and any(
                h.key == key_int or (scan_code > 0 and h.scan_code == scan_code)
                for h in self._held
            ):
                return True, None, False
            return False, None, False

        if is_auto_repeat:
            return True, None, False

        speed, label = binding
        prev_speed = self.effective_speed
        was_empty = not self._held

        # Avoid duplicate entries for the same chord.
        self._held = [h for h in self._held if not (h.key == key_int and h.mods == mods)]
        self._held.append(_ActiveHold(key_int, mods, speed, label, int(scan_code or 0)))

        should_play = False
        if was_empty and not was_playing:
            self._hold_started_playback = True
            should_play = True

        new_speed = self.effective_speed if self.effective_speed != prev_speed else None
        return True, new_speed, should_play

    def handle_key_release(
        self,
        key: int,
        modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
        *,
        is_auto_repeat: bool = False,
        scan_code: int = 0,
    ) -> Tuple[bool, Optional[float], bool]:
        """Process a key-release event.

        Returns ``(matched, new_speed, should_pause)``:
        * ``matched`` is True when an active hold was affected (or swallowed as
          an auto-repeat release of a held key).
        * ``new_speed`` is the new effective speed if it changed, else None.
        * ``should_pause`` is True when the last hold ended and it had
          auto-started playback from paused.
        """
        if not self._held:
            return False, None, False

        key_int = int(key)
        scan = int(scan_code or 0)
        released_mod = _MODIFIER_KEY_TO_FLAG.get(key_int)

        def matches(entry: _ActiveHold) -> bool:
            if entry.key == key_int:
                return True
            if scan > 0 and entry.scan_code > 0 and entry.scan_code == scan:
                return True
            if released_mod is not None and bool(entry.mods & released_mod):
                return True
            return False

        affected = any(matches(h) for h in self._held)
        if not affected:
            return False, None, False
        if is_auto_repeat:
            return True, None, False

        prev_speed = self.effective_speed
        self._held = [h for h in self._held if not matches(h)]

        should_pause = False
        if not self._held and self._hold_started_playback:
            self._hold_started_playback = False
            should_pause = True

        new_speed = self.effective_speed if self.effective_speed != prev_speed else None
        return True, new_speed, should_pause

    def release_all(self) -> Tuple[bool, float, bool]:
        """Release every held shortcut (e.g. on focus loss).

        Returns ``(was_holding, base_speed, should_pause)``.
        """
        was_holding = bool(self._held)
        should_pause = self._hold_started_playback
        self._held.clear()
        self._hold_started_playback = False
        return was_holding, self._base_speed, should_pause


# --------------------------------------------------------------------------- #
# Serialisation & QSettings persistence
# --------------------------------------------------------------------------- #


def serialize_shortcuts(shortcuts: Iterable[SpeedShortcut]) -> str:
    payload = [{"key": s.key, "speed": float(s.speed)} for s in shortcuts]
    return json.dumps(payload, ensure_ascii=True)


def deserialize_shortcuts(raw: object) -> Optional[List[SpeedShortcut]]:
    """Decode a JSON shortcut list; returns ``None`` if *raw* is missing/invalid."""
    if not raw or not isinstance(raw, str):
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, list):
        return None

    result: List[SpeedShortcut] = []
    seen: set[str] = set()
    for entry in data:
        if not isinstance(entry, dict):
            continue
        norm = normalize_shortcut(str(entry.get("key", "")))
        if not norm or norm in RESERVED_SHORTCUTS or norm in seen:
            continue
        try:
            speed = clamp_play_speed(float(entry.get("speed", 0)))
        except (TypeError, ValueError):
            continue
        seen.add(norm)
        result.append(SpeedShortcut(norm, speed))
    return result


def load_play_config(settings: Optional[QSettings] = None) -> PlayConfig:
    """Load persisted Play Mode settings, falling back to defaults."""
    try:
        store = settings or QSettings(_SETTINGS_ORG, _SETTINGS_APP)
        raw_jump = store.value(_KEY_JUMP_SECONDS, DEFAULT_JUMP_SECONDS)
        raw_shortcuts = store.value(_KEY_SPEED_SHORTCUTS, None)
        raw_volume = store.value(_KEY_VOLUME, DEFAULT_VOLUME)
    except Exception:
        return PlayConfig()

    jump = clamp_jump_seconds(raw_jump)
    try:
        volume = max(0.0, min(1.0, float(raw_volume)))
    except (TypeError, ValueError):
        volume = DEFAULT_VOLUME

    shortcuts = deserialize_shortcuts(raw_shortcuts)
    if shortcuts is None:
        shortcuts = list(DEFAULT_SPEED_SHORTCUTS)
    return PlayConfig(jump_seconds=jump, speed_shortcuts=shortcuts, volume=volume)


def save_play_config(config: PlayConfig, settings: Optional[QSettings] = None) -> None:
    """Persist Play Mode settings to QSettings."""
    try:
        store = settings or QSettings(_SETTINGS_ORG, _SETTINGS_APP)
        store.setValue(_KEY_JUMP_SECONDS, float(config.jump_seconds))
        store.setValue(_KEY_SPEED_SHORTCUTS, serialize_shortcuts(config.speed_shortcuts))
        store.setValue(_KEY_VOLUME, float(config.volume))
    except Exception:
        pass
