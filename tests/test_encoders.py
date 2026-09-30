"""Tests for the per-encoder profiles behind the codec picker.

Each encoder speaks its own dialect - x264 takes a named ``-preset``, SVT-AV1
a numbered one, libvpx/libaom a ``-cpu-used`` value where higher is faster -
and FFmpeg aborts on options an encoder does not define. These tests pin down
that every profile emits only its own vocabulary, and that values can never
leak from one encoder to another.

Pure functions only: no FFmpeg process is started.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from swiftcut.core import ffmpeg_engine
from swiftcut.core.ffmpeg_engine import (BALANCE_PRESETS, ENCODER_PROFILES,
                                         ExportSettings, audio_codec_for,
                                         build_clip_task, build_export_plan,
                                         encoder_profile, pick_video_encoder)

SRC = Path("input.mp4")
ENCODERS = [p.encoder for p in ENCODER_PROFILES]


def video_args(settings: ExportSettings) -> list:
    """The slice of the command line between -c:v and -pix_fmt."""
    args = build_clip_task(SRC, Path("out" + settings.container), settings).args
    return args[args.index("-c:v"):args.index("-pix_fmt")]


def value_after(args: list, flag: str) -> str:
    return args[args.index(flag) + 1]


# ------------------------------------------------------- profile invariants --

@pytest.mark.parametrize("profile", ENCODER_PROFILES, ids=ENCODERS)
def test_every_balance_preset_is_defined(profile):
    assert set(profile.quality_presets) == set(BALANCE_PRESETS)
    if profile.has_speed:
        assert set(profile.speed_presets) == set(BALANCE_PRESETS)


@pytest.mark.parametrize("profile", ENCODER_PROFILES, ids=ENCODERS)
def test_preset_values_are_offered_options(profile):
    """A preset must never select a speed or quality the UI cannot show."""
    low, high = profile.quality_range
    for name in BALANCE_PRESETS:
        assert low <= profile.quality_presets[name] <= high
        if profile.has_speed:
            assert profile.speed_presets[name] in profile.speed_options


@pytest.mark.parametrize("profile", ENCODER_PROFILES, ids=ENCODERS)
def test_quality_tiers_are_ordered(profile):
    """Lower is better on every scale used: Archival < Balanced < Web Fast."""
    q = profile.quality_presets
    assert q["Archival Quality"] < q["Balanced"] < q["Web Fast"]


@pytest.mark.parametrize("profile", [p for p in ENCODER_PROFILES if p.has_speed],
                         ids=[p.encoder for p in ENCODER_PROFILES if p.has_speed])
def test_archival_is_never_faster_than_web_fast(profile):
    order = profile.speed_options                     # fastest -> slowest
    s = profile.speed_presets
    assert order.index(s["Web Fast"]) <= order.index(s["Balanced"]) \
        <= order.index(s["Archival Quality"])


@pytest.mark.parametrize("profile", ENCODER_PROFILES, ids=ENCODERS)
def test_slider_range_sits_inside_encoder_limits(profile):
    lo, hi = profile.quality_range
    limit_lo, limit_hi = profile.quality_limits
    assert limit_lo <= lo < hi <= limit_hi


def test_measured_non_monotonic_speeds_are_not_offered():
    """Checked on FFmpeg 9.0.1: libvpx cpu-used 5 was slower than 4, and
    libaom 7/8 were no faster than 6. Offering them would mislabel them."""
    assert "5" not in encoder_profile("libvpx-vp9").speed_options
    assert not {"7", "8"} & set(encoder_profile("libaom-av1").speed_options)


# ------------------------------------------------------------ argument shape --

def test_x264_uses_named_preset_and_crf():
    args = video_args(ExportSettings(video_codec="libx264", crf=21, preset="slow"))
    assert args == ["-c:v", "libx264", "-crf", "21", "-preset", "slow"]


def test_x265_tags_hvc1_for_apple_in_mp4_and_mov_only():
    for container in (".mp4", ".mov"):
        args = video_args(ExportSettings(video_codec="libx265", container=container))
        assert value_after(args, "-tag:v") == "hvc1"
    mkv = video_args(ExportSettings(video_codec="libx265", container=".mkv"))
    assert "-tag:v" not in mkv


def test_svt_av1_uses_a_numeric_preset():
    args = video_args(ExportSettings(video_codec="libsvtav1", crf=32, preset="8"))
    assert value_after(args, "-preset") == "8"
    assert "-cpu-used" not in args


def test_libaom_uses_cpu_used_and_pure_crf():
    args = video_args(ExportSettings(video_codec="libaom-av1", crf=32, preset="6"))
    assert value_after(args, "-cpu-used") == "6"
    assert value_after(args, "-b:v") == "0"
    assert "-preset" not in args


def test_vp9_uses_cpu_used_with_good_deadline():
    args = video_args(ExportSettings(video_codec="libvpx-vp9", crf=32, preset="3",
                                     container=".webm"))
    assert value_after(args, "-cpu-used") == "3"
    assert value_after(args, "-deadline") == "good"
    assert value_after(args, "-b:v") == "0"
    assert "-preset" not in args


def test_mpeg4_has_no_speed_flag_at_all():
    args = video_args(ExportSettings(video_codec="mpeg4", crf=5, preset="medium"))
    assert args == ["-c:v", "mpeg4", "-q:v", "5"]


# ------------------------------------------------- values cannot leak across --

@pytest.mark.parametrize("encoder, container, expected", [
    ("libvpx-vp9", ".webm", "3"),       # x264's "medium" means nothing to libvpx
    ("libaom-av1", ".mp4", "6"),
    ("libsvtav1", ".mp4", "8"),         # SVT-AV1 would reject a name outright
])
def test_foreign_speed_falls_back_to_balanced(encoder, container, expected):
    args = video_args(ExportSettings(video_codec=encoder, preset="medium",
                                     container=container))
    flag = encoder_profile(encoder).speed_flag
    assert value_after(args, flag) == expected


@pytest.mark.parametrize("encoder, container, too_high, limit", [
    ("libx264", ".mp4", 70, "51"),
    ("libvpx-vp9", ".webm", 99, "63"),
    ("mpeg4", ".mp4", 50, "31"),
])
def test_quality_is_clamped_to_the_encoders_own_limits(encoder, container,
                                                        too_high, limit):
    args = video_args(ExportSettings(video_codec=encoder, crf=too_high,
                                     container=container))
    flag = encoder_profile(encoder).quality_flag
    assert value_after(args, flag) == limit


def test_vp9_accepts_crf_above_x264s_ceiling():
    """VP9's scale runs to 63; an x264-era 0-51 clamp would silently cap it."""
    args = video_args(ExportSettings(video_codec="libvpx-vp9", crf=58,
                                     container=".webm"))
    assert value_after(args, "-crf") == "58"


# --------------------------------------------------------- containers / audio --

def test_incompatible_container_is_rejected_with_a_clear_message():
    with pytest.raises(ValueError, match="cannot be written to .webm"):
        build_clip_task(SRC, Path("out.webm"),
                        ExportSettings(video_codec="libx264", container=".webm"))


def test_unknown_encoder_is_rejected():
    with pytest.raises(ValueError, match="Unsupported video encoder"):
        build_clip_task(SRC, Path("out.mp4"), ExportSettings(video_codec="libfoo"))


def test_bad_merge_fails_before_creating_a_temp_directory(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(ffmpeg_engine.tempfile, "mkdtemp",
                        lambda **kw: made.append(kw) or str(tmp_path))
    with pytest.raises(ValueError):
        build_export_plan(SRC, tmp_path, ExportSettings(container=".webm"),
                          [(0.0, 1.0), (2.0, 3.0)], merge=True, source_duration=5.0)
    assert not made


def test_webm_audio_is_forced_to_opus():
    args = build_clip_task(SRC, Path("out.webm"),
                           ExportSettings(video_codec="libvpx-vp9", container=".webm",
                                          audio_codec="aac")).args
    assert value_after(args, "-c:a") == "libopus"


def test_faststart_only_for_mp4_and_mov():
    for container, expected in ((".mp4", True), (".mov", True), (".mkv", False)):
        args = build_clip_task(SRC, Path("out" + container),
                               ExportSettings(container=container)).args
        assert ("-movflags" in args) is expected
    webm = build_clip_task(SRC, Path("out.webm"),
                           ExportSettings(video_codec="libvpx-vp9", container=".webm")).args
    assert "-movflags" not in webm


def test_merged_hevc_keeps_its_hvc1_tag(tmp_path):
    plan = build_export_plan(SRC, tmp_path,
                             ExportSettings(video_codec="libx265", container=".mp4"),
                             [(0.0, 1.0), (2.0, 3.0)], merge=True, source_duration=5.0)
    concat = plan[-1].args
    assert value_after(concat, "-tag:v") == "hvc1"      # a stream copy must repeat it


def test_audio_codec_for_containers(monkeypatch):
    monkeypatch.setattr(ffmpeg_engine, "available_audio_encoders",
                        lambda ffmpeg=None: {"aac", "libopus", "libvorbis"})
    assert audio_codec_for(".mp4") == "aac"
    assert audio_codec_for(".mkv") == "aac"
    assert audio_codec_for(".webm") == "libopus"
    monkeypatch.setattr(ffmpeg_engine, "available_audio_encoders",
                        lambda ffmpeg=None: {"aac", "libvorbis"})
    assert audio_codec_for(".webm") == "libvorbis"


# ------------------------------------------------------------- default choice --

@pytest.mark.parametrize("available, expected", [
    ({"libx264", "libx265", "mpeg4"}, "libx264"),
    ({"libx265", "libvpx-vp9", "mpeg4"}, "libx265"),       # LGPL-style build
    ({"libaom-av1", "libvpx-vp9", "mpeg4"}, "libaom-av1"),
    ({"mpeg4"}, "mpeg4"),
    ({"libopenh264", "mpeg4"}, "mpeg4"),                   # no profile -> skipped
])
def test_default_encoder_follows_preference(monkeypatch, available, expected):
    monkeypatch.setattr(ffmpeg_engine, "available_encoders",
                        lambda ffmpeg=None: set(available))
    assert pick_video_encoder("ffmpeg") == expected
