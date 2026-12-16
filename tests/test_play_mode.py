"""Tests for Play Mode configuration, shortcut validation and hold-to-speed state.

Pure logic only: runs headless alongside the rest of the test suite.
"""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QSettings, Qt

from swiftcut.core.play_config import (DEFAULT_JUMP_SECONDS,
                                       DEFAULT_SPEED_SHORTCUTS,
                                       MAX_JUMP_SECONDS, MAX_PLAY_SPEED,
                                       MIN_JUMP_SECONDS, MIN_PLAY_SPEED,
                                       HoldSpeedController, PlayConfig,
                                       SpeedShortcut, compute_jump_target,
                                       deserialize_shortcuts, format_seconds,
                                       format_speed, load_play_config,
                                       normalize_shortcut, parse_shortcut,
                                       save_play_config, serialize_shortcuts,
                                       validate_shortcuts)

NO_MOD = Qt.KeyboardModifier.NoModifier
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
KEYPAD = Qt.KeyboardModifier.KeypadModifier


# --------------------------------------------------------------- defaults ----

def test_default_config_has_jump_and_multiple_speed_shortcuts():
    cfg = PlayConfig()
    assert cfg.jump_seconds == DEFAULT_JUMP_SECONDS
    assert len(cfg.speed_shortcuts) >= 4
    speeds = [s.speed for s in cfg.speed_shortcuts]
    assert 1.5 in speeds and 2.0 in speeds
    valid, errors = validate_shortcuts(cfg.speed_shortcuts)
    assert not errors
    assert len(valid) == len(DEFAULT_SPEED_SHORTCUTS)


def test_config_clamps_out_of_range_values():
    cfg = PlayConfig(
        jump_seconds=9999.0,
        speed_shortcuts=[SpeedShortcut("1", 0.01), SpeedShortcut("2", 99.0)],
        volume=2.5,
    )
    assert cfg.jump_seconds == MAX_JUMP_SECONDS
    assert cfg.speed_shortcuts[0].speed == MIN_PLAY_SPEED
    assert cfg.speed_shortcuts[1].speed == MAX_PLAY_SPEED
    assert cfg.volume == 1.0

    low = PlayConfig(jump_seconds=0.0, volume=-1.0)
    assert low.jump_seconds == MIN_JUMP_SECONDS
    assert low.volume == 0.0


# -------------------------------------------------------- jump clamping ----

@pytest.mark.parametrize("current_ms, delta_s, duration_ms, expected", [
    (10_000, 5.0, 60_000, 15_000),
    (10_000, -5.0, 60_000, 5_000),
    (2_000, -5.0, 60_000, 0),
    (58_000, 5.0, 60_000, 60_000),
    (10_000, 2.5, 60_000, 12_500),
    (1_000, -10.0, 0, 0),
])
def test_compute_jump_target_clamps_to_bounds(current_ms, delta_s, duration_ms, expected):
    assert compute_jump_target(current_ms, delta_s, duration_ms) == expected


# --------------------------------------------------------- shortcuts ----

@pytest.mark.parametrize("raw, expected", [
    ("1", "1"),
    ("a", "A"),
    ("  shift+d ", "Shift+D"),
    ("Ctrl+2", "Ctrl+2"),
    ("Ctrl+K, Ctrl+C", "Ctrl+K"),   # single-chord only
    ("", ""),
])
def test_normalize_shortcut(raw, expected):
    assert normalize_shortcut(raw) == expected


def test_parse_shortcut_extracts_key_and_modifiers():
    assert parse_shortcut("2") == (int(Qt.Key.Key_2), NO_MOD)
    assert parse_shortcut("Ctrl+2") == (int(Qt.Key.Key_2), CTRL)
    assert parse_shortcut("Shift+D") == (int(Qt.Key.Key_D), SHIFT)
    assert parse_shortcut("") is None


def test_validate_shortcuts_catches_empty_reserved_and_duplicate():
    valid, errors = validate_shortcuts([
        SpeedShortcut("", 1.5),
        SpeedShortcut("Space", 2.0),
        SpeedShortcut("Left", 2.5),
        SpeedShortcut("2", 2.0),
        SpeedShortcut("2", 3.0),
        SpeedShortcut("Shift+Left", 2.5),   # modified arrow is allowed
    ])
    reasons = [r for r, _ in errors]
    assert reasons == ["empty", "reserved", "reserved", "duplicate"]
    assert [s.key for s in valid] == ["2", "Shift+Left"]


# ------------------------------------------------------- persistence ----

def test_serialize_and_deserialize_shortcuts_roundtrip():
    original = [SpeedShortcut("1", 1.5), SpeedShortcut("Shift+D", 2.75)]
    raw = serialize_shortcuts(original)
    assert deserialize_shortcuts(raw) == original


def test_deserialize_handles_corrupt_or_reserved_entries():
    assert deserialize_shortcuts(None) is None
    assert deserialize_shortcuts("not json") is None
    assert deserialize_shortcuts("{}") is None
    cleaned = deserialize_shortcuts(
        '[{"key": "Space", "speed": 2.0}, {"key": "3", "speed": 3.0}, '
        '{"key": "3", "speed": 4.0}, {"key": "", "speed": 1.5}]'
    )
    assert cleaned == [SpeedShortcut("3", 3.0)]


def test_save_and_load_play_config_with_ini_file(tmp_path):
    ini = QSettings(str(tmp_path / "play.ini"), QSettings.Format.IniFormat)
    cfg = PlayConfig(
        jump_seconds=12.5,
        speed_shortcuts=[SpeedShortcut("Z", 0.5), SpeedShortcut("X", 2.5)],
        volume=0.65,
    )
    save_play_config(cfg, settings=ini)
    ini.sync()

    loaded = load_play_config(settings=ini)
    assert loaded.jump_seconds == pytest.approx(12.5)
    assert loaded.speed_shortcuts == cfg.speed_shortcuts
    assert loaded.volume == pytest.approx(0.65)


# -------------------------------------------- press-and-hold controller ----

def test_hold_press_switches_speed_and_release_restores_base():
    ctrl = HoldSpeedController(
        [SpeedShortcut("1", 1.5), SpeedShortcut("2", 2.0)],
        base_speed=1.0,
    )
    assert ctrl.effective_speed == 1.0
    assert not ctrl.is_holding

    # Press '2' -> immediately 2.0x
    matched, speed, should_play = ctrl.handle_key_press(Qt.Key.Key_2, NO_MOD)
    assert matched is True
    assert speed == pytest.approx(2.0)
    assert should_play is False
    assert ctrl.is_holding
    assert ctrl.effective_speed == pytest.approx(2.0)
    assert ctrl.active_shortcut_label == "2"

    # OS key auto-repeat while held -> swallowed, no state change
    matched, speed, should_play = ctrl.handle_key_press(
        Qt.Key.Key_2, NO_MOD, is_auto_repeat=True)
    assert matched is True
    assert speed is None
    assert ctrl.effective_speed == pytest.approx(2.0)

    matched, speed, should_pause = ctrl.handle_key_release(
        Qt.Key.Key_2, NO_MOD, is_auto_repeat=True)
    assert matched is True
    assert speed is None
    assert should_pause is False
    assert ctrl.is_holding

    # Real release -> back to base speed (1.0x)
    matched, speed, should_pause = ctrl.handle_key_release(Qt.Key.Key_2, NO_MOD)
    assert matched is True
    assert speed == pytest.approx(1.0)
    assert should_pause is False
    assert not ctrl.is_holding
    assert ctrl.effective_speed == pytest.approx(1.0)


def test_numpad_modifier_still_matches_digit_shortcut():
    ctrl = HoldSpeedController([SpeedShortcut("2", 2.0)], base_speed=1.0)
    matched, speed, _ = ctrl.handle_key_press(Qt.Key.Key_2, KEYPAD)
    assert matched and speed == pytest.approx(2.0)
    matched, speed, _ = ctrl.handle_key_release(Qt.Key.Key_2, KEYPAD)
    assert matched and speed == pytest.approx(1.0)


def test_stacked_holds_unwind_in_order():
    ctrl = HoldSpeedController(
        [SpeedShortcut("1", 1.5), SpeedShortcut("2", 2.5)],
        base_speed=1.25,
    )
    ctrl.handle_key_press(Qt.Key.Key_1, NO_MOD)
    assert ctrl.effective_speed == pytest.approx(1.5)

    # Press second speed key while holding first
    _, speed, _ = ctrl.handle_key_press(Qt.Key.Key_2, NO_MOD)
    assert speed == pytest.approx(2.5)
    assert ctrl.effective_speed == pytest.approx(2.5)

    # Release second -> drops back to first held key (1.5x)
    _, speed, _ = ctrl.handle_key_release(Qt.Key.Key_2, NO_MOD)
    assert speed == pytest.approx(1.5)
    assert ctrl.is_holding

    # Release first -> drops back to base speed (1.25x)
    _, speed, _ = ctrl.handle_key_release(Qt.Key.Key_1, NO_MOD)
    assert speed == pytest.approx(1.25)
    assert not ctrl.is_holding


def test_releasing_modifier_ends_modified_shortcut_hold():
    ctrl = HoldSpeedController([SpeedShortcut("Shift+D", 3.0)], base_speed=1.0)
    matched, speed, _ = ctrl.handle_key_press(Qt.Key.Key_D, SHIFT, scan_code=32)
    assert matched and speed == pytest.approx(3.0)

    # User releases Shift before D
    matched, speed, _ = ctrl.handle_key_release(Qt.Key.Key_Shift, NO_MOD)
    assert matched and speed == pytest.approx(1.0)
    assert not ctrl.is_holding


def test_scan_code_releases_key_even_if_modifier_changed_mid_hold():
    ctrl = HoldSpeedController([SpeedShortcut("1", 1.5)], base_speed=1.0)
    ctrl.handle_key_press(Qt.Key.Key_1, NO_MOD, scan_code=2)
    assert ctrl.is_holding

    # User presses Shift while holding '1', then releases physical '1' -> Qt
    # reports Key_Exclam with the same scan_code=2.
    matched, speed, _ = ctrl.handle_key_release(
        Qt.Key.Key_Exclam, SHIFT, scan_code=2)
    assert matched and speed == pytest.approx(1.0)
    assert not ctrl.is_holding


def test_hold_from_paused_temporarily_plays_and_pauses_on_release():
    ctrl = HoldSpeedController([SpeedShortcut("2", 2.0)], base_speed=1.0)
    matched, speed, should_play = ctrl.handle_key_press(
        Qt.Key.Key_2, NO_MOD, was_playing=False)
    assert matched and speed == pytest.approx(2.0) and should_play is True

    matched, speed, should_pause = ctrl.handle_key_release(Qt.Key.Key_2, NO_MOD)
    assert matched and speed == pytest.approx(1.0) and should_pause is True


def test_manual_play_toggle_during_hold_prevents_auto_pause_on_release():
    ctrl = HoldSpeedController([SpeedShortcut("2", 2.0)], base_speed=1.0)
    ctrl.handle_key_press(Qt.Key.Key_2, NO_MOD, was_playing=False)
    ctrl.clear_hold_started_playback()
    _, speed, should_pause = ctrl.handle_key_release(Qt.Key.Key_2, NO_MOD)
    assert speed == pytest.approx(1.0) and should_pause is False


def test_release_all_clears_stuck_holds_on_focus_loss():
    ctrl = HoldSpeedController([SpeedShortcut("3", 3.0)], base_speed=1.25)
    ctrl.handle_key_press(Qt.Key.Key_3, NO_MOD, was_playing=False)
    was_holding, base, should_pause = ctrl.release_all()
    assert was_holding is True
    assert base == pytest.approx(1.25)
    assert should_pause is True
    assert not ctrl.is_holding
    assert ctrl.effective_speed == pytest.approx(1.25)


def test_changing_base_speed_while_holding_preserves_hold():
    ctrl = HoldSpeedController([SpeedShortcut("2", 2.0)], base_speed=1.0)
    ctrl.handle_key_press(Qt.Key.Key_2, NO_MOD)
    assert ctrl.set_base_speed(1.25) == pytest.approx(2.0)
    _, speed, _ = ctrl.handle_key_release(Qt.Key.Key_2, NO_MOD)
    assert speed == pytest.approx(1.25)


def test_formatting_helpers():
    assert format_speed(2.0) == "2x"
    assert format_speed(1.5) == "1.5x"
    assert format_seconds(5.0) == "5s"
    assert format_seconds(2.5) == "2.5s"
