"""Unit tests for the ffmpeg renderer helpers (no ffmpeg process needed)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agents.video.renderer import (
    RenderSpec,
    VideoRenderError,
    _rotation_degrees,
    build_ffmpeg_args,
    even_dimensions,
    parse_ffmpeg_progress,
    plan_image_durations,
)


def _spec(
    tmp_path: Path,
    *,
    with_audio: bool,
    images: int = 2,
    subtitles: Path | None = None,
) -> RenderSpec:
    paths = tuple(tmp_path / f"img{i}.png" for i in range(images))
    return RenderSpec(
        images=paths,
        audio=tmp_path / "voice.mp3" if with_audio else None,
        output=tmp_path / "out.mp4",
        width=1280,
        height=720,
        duration=10.0,
        image_durations=(5.0,) * images,
        has_audio=with_audio,
        fps=30,
        crf=23,
        preset="veryfast",
        subtitles=subtitles,
    )


def test_even_dimensions_scales_and_rounds() -> None:
    assert even_dimensions(1281, 721, 1920) == (1280, 720)
    assert even_dimensions(4000, 3000, 1920) == (1920, 1440)
    assert even_dimensions(1, 1, 1920) == (2, 2)
    with pytest.raises(VideoRenderError):
        even_dimensions(0, 100, 1920)


def test_plan_image_durations() -> None:
    assert plan_image_durations(3, None, 3.0) == (3.0, 3.0, 3.0)
    durations = plan_image_durations(3, 10.0, 3.0)
    assert durations == (10.0 / 3, 10.0 / 3, 10.0 - (10.0 / 3) * 2)
    assert plan_image_durations(1, 8.0, 3.0) == (8.0,)
    with pytest.raises(VideoRenderError):
        plan_image_durations(2, 0.0, 3.0)
    with pytest.raises(VideoRenderError):
        plan_image_durations(0, None, 3.0)


def test_parse_ffmpeg_progress() -> None:
    assert parse_ffmpeg_progress("out_time_us=5000000", 10.0) == 50
    assert parse_ffmpeg_progress("out_time_ms=5000000", 10.0) == 50
    assert parse_ffmpeg_progress("out_time_us=99999999", 10.0) == 99
    assert parse_ffmpeg_progress("progress=end", 10.0) == 100
    assert parse_ffmpeg_progress("out_time_us=abc", 10.0) is None
    assert parse_ffmpeg_progress("frame=10", 10.0) is None


def test_build_ffmpeg_args_with_audio(tmp_path: Path) -> None:
    spec = _spec(tmp_path, with_audio=True)
    args = build_ffmpeg_args(spec, ffmpeg_path="ffmpeg")
    filter_graph = args[args.index("-filter_complex") + 1]
    assert "concat=n=2:v=1:a=0" in filter_graph
    assert "scale=1280:720" in filter_graph
    assert "libx264" in args
    assert "aac" in args
    assert "+faststart" in args
    assert "-progress" in args
    assert "anullsrc" not in args
    assert str(spec.images[0]) in args
    assert str(spec.images[0]) not in filter_graph
    assert str(spec.audio) in args


def test_build_ffmpeg_args_silent_single_image(tmp_path: Path) -> None:
    spec = _spec(tmp_path, with_audio=False, images=1)
    args = build_ffmpeg_args(spec, ffmpeg_path="ffmpeg")
    filter_graph = args[args.index("-filter_complex") + 1]
    assert "concat=n=" not in filter_graph
    assert "anullsrc=channel_layout=stereo:sample_rate=44100" in args
    assert "[v0]" in args
    assert "ass=" not in filter_graph


def test_build_ffmpeg_args_burns_subtitles(tmp_path: Path) -> None:
    subtitle = tmp_path / "subtitles.ass"
    spec = _spec(tmp_path, with_audio=False, images=1, subtitles=subtitle)
    args = build_ffmpeg_args(spec, ffmpeg_path="ffmpeg")
    filter_graph = args[args.index("-filter_complex") + 1]
    assert "[v0]ass=subtitles.ass[vsub]" in filter_graph
    assert "[vsub]" in args
    assert "-vf" not in args
    assert str(subtitle) not in filter_graph
    # The relative name is resolved by render() running ffmpeg in the output directory.
    assert args[args.index("-map") + 1] == "[vsub]"


def test_build_ffmpeg_args_burns_subtitles_after_concat(tmp_path: Path) -> None:
    spec = _spec(tmp_path, with_audio=True, images=2, subtitles=tmp_path / "subtitles.ass")
    args = build_ffmpeg_args(spec, ffmpeg_path="ffmpeg")
    filter_graph = args[args.index("-filter_complex") + 1]
    assert "concat=n=2:v=1:a=0" in filter_graph
    assert "[v]ass=subtitles.ass[vsub]" in filter_graph
    assert args[args.index("-map") + 1] == "[vsub]"


def test_rotation_degrees_reads_side_data_then_tags() -> None:
    assert _rotation_degrees({"side_data_list": [{"rotation": -90}]}) == -90
    assert _rotation_degrees({"tags": {"rotate": "90"}}) == 90
    assert (
        _rotation_degrees({"side_data_list": [{"side_data_type": "x"}], "tags": {"rotate": "90"}})
        == 90
    )
    assert _rotation_degrees({}) == 0
