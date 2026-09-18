"""Tests for the FFmpeg command builders and formatting helpers.

These never launch FFmpeg: every ``build_*`` function is pure, which is the
whole point of keeping command construction separate from execution.

Run with::

    pytest -q
"""

from __future__ import annotations

from pathlib import Path

import pytest

from swiftcut.core.ffmpeg_engine import (ExportSettings, atempo_chain,
                                         build_audio_filters, build_clip_task,
                                         build_export_plan, build_video_filters,
                                         crf_to_qscale, format_frame_stamp,
                                         format_size, format_timecode,
                                         sanitize_stem, unique_path)

SRC = Path("input.mp4")


# --------------------------------------------------------------- filters ----

@pytest.mark.parametrize("speed, expected", [
    (1.0, ["atempo=1"]),
    (1.5, ["atempo=1.5"]),
    (2.0, ["atempo=2"]),
    (4.0, ["atempo=2", "atempo=2"]),
    (8.0, ["atempo=2", "atempo=2", "atempo=2"]),
    (0.5, ["atempo=0.5"]),
    (0.25, ["atempo=0.5", "atempo=0.5"]),
])
def test_atempo_chain_stays_in_range(speed, expected):
    assert atempo_chain(speed) == expected


@pytest.mark.parametrize("speed", [0.1, 0.2, 0.7, 1.0, 3.3, 7.3, 10.0, 13.5, 20.0])
def test_atempo_factors_multiply_back_to_speed(speed):
    product = 1.0
    for factor in atempo_chain(speed):
        product *= float(factor.split("=")[1])
    assert product == pytest.approx(speed, rel=1e-3)


def test_atempo_rejects_non_positive_speed():
    with pytest.raises(ValueError):
        atempo_chain(0)


def test_video_filters_use_reciprocal_pts():
    assert build_video_filters(2.0) == ["setpts=0.500000*PTS"]
    assert build_video_filters(0.5) == ["setpts=2.000000*PTS"]


def test_video_filters_scale_to_even_width():
    assert build_video_filters(1.0, 720) == ["scale=-2:720"]


def test_unity_speed_adds_no_filters():
    assert build_video_filters(1.0) == []
    assert build_audio_filters(1.0) == []


def test_pitch_shift_mode_resamples():
    chain = build_audio_filters(2.0, "drop_pitch")
    assert any(f.startswith("asetrate=") for f in chain)


# ------------------------------------------------------------ clip tasks ----

def test_clip_task_seeks_on_the_input_side():
    task = build_clip_task(SRC, Path("out.mp4"), ExportSettings(), start=5.0,
                           duration=2.0)
    args = task.args
    # Input-side -ss/-t decode far less of the file than output-side seeking.
    assert args.index("-ss") < args.index("-i")
    assert args.index("-t") < args.index("-i")
    assert args[args.index("-t") + 1] == "2.000"


def test_clip_task_out_duration_accounts_for_speed():
    task = build_clip_task(SRC, Path("out.mp4"), ExportSettings(speed=4.0),
                           start=0.0, duration=8.0)
    assert task.out_duration == pytest.approx(2.0)


def test_mute_drops_audio_entirely():
    task = build_clip_task(SRC, Path("out.mp4"),
                           ExportSettings(speed=2.0, audio_mode="mute"))
    assert "-an" in task.args
    assert "-af" not in task.args


def test_source_without_audio_gets_an():
    task = build_clip_task(SRC, Path("out.mp4"), ExportSettings(speed=2.0),
                           has_audio=False)
    assert "-an" in task.args


def test_crf_encoders_get_crf_and_preset():
    task = build_clip_task(SRC, Path("out.mp4"),
                           ExportSettings(crf=21, preset="slow",
                                          video_codec="libx264"))
    assert task.args[task.args.index("-crf") + 1] == "21"
    assert task.args[task.args.index("-preset") + 1] == "slow"


def test_non_crf_encoders_fall_back_to_qscale():
    # FFmpeg aborts on -crf for encoders that do not define it, so builds
    # without libx264 must get -q:v instead.
    task = build_clip_task(SRC, Path("out.mp4"),
                           ExportSettings(crf=25, video_codec="mpeg4"))
    assert "-crf" not in task.args
    assert "-preset" not in task.args
    assert task.args[task.args.index("-q:v") + 1] == str(crf_to_qscale(25))


def test_crf_to_qscale_endpoints():
    assert crf_to_qscale(18) == 2
    assert crf_to_qscale(32) == 12
    assert crf_to_qscale(0) == 2        # clamped
    assert crf_to_qscale(99) == 12      # clamped


def test_progress_is_always_requested():
    task = build_clip_task(SRC, Path("out.mp4"), ExportSettings())
    assert "-progress" in task.args and "pipe:1" in task.args


# ----------------------------------------------------------- export plan ----

def test_no_segments_exports_the_whole_clip(tmp_path):
    plan = build_export_plan(SRC, tmp_path, ExportSettings(), [], merge=False,
                             source_duration=12.0)
    assert len(plan) == 1
    assert plan[0].out_duration == pytest.approx(12.0)


def test_segments_produce_numbered_clips(tmp_path):
    plan = build_export_plan(SRC, tmp_path, ExportSettings(),
                             [(1.0, 2.0), (5.0, 7.0)], merge=False,
                             source_duration=10.0, stem="holiday")
    assert len(plan) == 2
    assert "holiday_clip_01" in plan[0].output.name
    assert "holiday_clip_02" in plan[1].output.name


def test_segments_are_sorted_by_start_time(tmp_path):
    plan = build_export_plan(SRC, tmp_path, ExportSettings(),
                             [(8.0, 9.0), (1.0, 2.0)], merge=False,
                             source_duration=10.0)
    first_start = plan[0].args[plan[0].args.index("-ss") + 1]
    assert first_start == "1.000"


def test_merge_adds_a_concat_task(tmp_path):
    plan = build_export_plan(SRC, tmp_path, ExportSettings(),
                             [(1.0, 2.0), (5.0, 7.0)], merge=True,
                             source_duration=10.0)
    assert len(plan) == 3
    concat = plan[-1]
    assert concat.concat_inputs is not None and len(concat.concat_inputs) == 2
    assert "copy" in concat.args          # stream copy, no second re-encode
    assert len(concat.cleanup) >= 2       # temp parts are cleaned up afterwards


def test_speed_is_reflected_in_the_output_name(tmp_path):
    plan = build_export_plan(SRC, tmp_path, ExportSettings(speed=2.0), [],
                             merge=False, source_duration=10.0)
    assert "2x" in plan[0].output.name


# ------------------------------------------------------------ formatting ----

@pytest.mark.parametrize("seconds, expected", [
    (0, "00:00:00"),
    (61, "00:01:01"),
    (3661, "01:01:01"),
])
def test_format_timecode(seconds, expected):
    assert format_timecode(seconds) == expected


def test_format_timecode_with_milliseconds():
    assert format_timecode(93.5, True) == "00:01:33.500"


def test_format_timecode_survives_float_error():
    # 2.9999996 must not render as "00:00:02.1000".
    assert format_timecode(2.9999996, True) == "00:00:03.000"


@pytest.mark.parametrize("frame, fps, expected", [
    (84, 30.0, "00-00-02-24"),    # 84/30 is 2.7999... in binary
    (0, 30.0, "00-00-00-00"),
    (2524, 30.0, "00-01-24-04"),
])
def test_frame_stamp_rounds_rather_than_truncates(frame, fps, expected):
    assert format_frame_stamp(frame / fps, fps) == expected


def test_frame_stamp_never_exceeds_the_frame_rate():
    for frame in range(0, 300):
        stamp = format_frame_stamp(frame / 30.0, 30.0)
        assert int(stamp.split("-")[-1]) < 30


def test_sanitize_stem_strips_illegal_characters():
    assert sanitize_stem('my:clip*?"<>|') == "my_clip______"
    assert sanitize_stem("   ") == "output"


def test_unique_path_avoids_clobbering(tmp_path):
    target = tmp_path / "clip.mp4"
    assert unique_path(target) == target
    target.write_bytes(b"")
    assert unique_path(target).name == "clip_1.mp4"


def test_format_size():
    assert format_size(512) == "512 B"
    assert format_size(2048) == "2.0 KB"
