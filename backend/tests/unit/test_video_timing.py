"""Unit tests for TTS-boundary anchored caption timing."""

from __future__ import annotations

import math

from app.agents.video.subtitles import (
    Cue,
    WordTiming,
    build_cues,
    build_timing,
)
from app.agents.video.types import SpeechBoundary


def test_build_timing_estimated_matches_build_cues() -> None:
    script = "第一句。第二句。第三句。"

    timing = build_timing(script, 9.0)

    assert timing.source == "estimated"
    assert timing.cues == tuple(build_cues(script, 9.0))
    assert [sentence.text for sentence in timing.sentences] == [
        "第一句",
        "第二句",
        "第三句",
    ]
    assert [cue.text for cue in timing.cues] == ["第一句", "第二句", "第三句"]


def test_build_timing_uses_sentence_boundaries() -> None:
    boundaries = [
        SpeechBoundary(0.1, 1.4, "第一句。"),
        SpeechBoundary(1.45, 4.0, "第二句。"),
        SpeechBoundary(4.1, 6.0, "第三句。"),
    ]

    timing = build_timing("第一句。第二句。第三句。", 6.5, boundaries)

    assert timing.source == "tts"
    assert timing.cues == (
        Cue(0.1, 1.4, "第一句"),
        Cue(1.45, 4.0, "第二句"),
        Cue(4.1, 6.0, "第三句"),
    )
    assert [sentence.start for sentence in timing.sentences] == [0.1, 1.45, 4.1]
    assert timing.sentences[-1].cue_end == len(timing.cues)
    assert timing.words == ()


def test_build_timing_uses_word_boundaries_and_emits_words() -> None:
    boundaries = [
        SpeechBoundary(0.0, 0.5, "第一", kind="word"),
        SpeechBoundary(0.5, 1.2, "句话。", kind="word"),
        SpeechBoundary(1.2, 1.7, "第二", kind="word"),
        SpeechBoundary(1.7, 2.4, "句话。", kind="word"),
    ]

    timing = build_timing("第一句话。第二句话。", 2.4, boundaries)

    assert timing.source == "tts"
    assert [cue.start for cue in timing.cues] == [0.0, 1.2]
    assert [cue.end for cue in timing.cues] == [1.2, 2.4]
    assert timing.words == (
        WordTiming(0.0, 0.5, "第一"),
        WordTiming(0.5, 1.2, "句话。"),
        WordTiming(1.2, 1.7, "第二"),
        WordTiming(1.7, 2.4, "句话。"),
    )


def test_build_timing_uses_word_windows_for_split_chunks() -> None:
    boundaries = [
        SpeechBoundary(0.0, 0.6, "第一段", kind="word"),
        SpeechBoundary(0.6, 1.1, "内容，", kind="word"),
        SpeechBoundary(1.1, 1.7, "第二段", kind="word"),
        SpeechBoundary(1.7, 2.2, "内容。", kind="word"),
    ]

    timing = build_timing(
        "第一段内容，第二段内容。",
        2.2,
        boundaries,
        max_chars=10,
    )

    assert timing.source == "tts"
    assert [cue.text for cue in timing.cues] == ["第一段内容", "第二段内容"]
    assert [(cue.start, cue.end) for cue in timing.cues] == [(0.0, 1.1), (1.1, 2.2)]


def test_timing_payload_includes_word_timings() -> None:
    from app.agents.video.runner import _timing_payload

    boundaries = [
        SpeechBoundary(0.0, 0.5, "第一", kind="word"),
        SpeechBoundary(0.5, 1.2, "句话。", kind="word"),
    ]
    timing = build_timing("第一句话。", 1.2, boundaries)

    payload = _timing_payload(timing)

    assert payload["words"] == [
        {"start": 0.0, "end": 0.5, "text": "第一"},
        {"start": 0.5, "end": 1.2, "text": "句话。"},
    ]


def test_build_timing_aggregates_one_boundary_across_sentences() -> None:
    boundaries = [SpeechBoundary(0.0, 4.0, "第一句。第二句。")]

    timing = build_timing("第一句。第二句。", 4.0, boundaries)

    assert timing.source == "tts"
    assert [cue.start for cue in timing.cues] == [0.0, 2.0]
    assert [cue.end for cue in timing.cues] == [2.0, 4.0]


def test_build_timing_splits_long_sentence_within_window() -> None:
    script = "第一段内容，第二段内容。"
    boundaries = [SpeechBoundary(0.0, 5.0, "第一段内容，第二段内容。")]

    timing = build_timing(script, 5.0, boundaries, max_chars=10)

    assert timing.source == "tts"
    assert [cue.text for cue in timing.cues] == ["第一段内容", "第二段内容"]
    assert timing.cues[0].start == 0.0
    assert timing.cues[-1].end == 5.0
    assert timing.cues[0].end == timing.cues[1].start
    sentence = timing.sentences[0]
    assert (sentence.cue_start, sentence.cue_end) == (0, 2)


def test_build_timing_falls_back_on_text_mismatch() -> None:
    boundaries = [SpeechBoundary(0.0, 2.0, "完全不同的内容。")]

    timing = build_timing("第一句。第二句。", 4.0, boundaries)

    assert timing.source == "estimated"


def test_build_timing_clamps_overlapping_boundaries() -> None:
    boundaries = [
        SpeechBoundary(0.0, 2.0, "第一句。"),
        SpeechBoundary(1.9, 4.0, "第二句。"),
    ]

    timing = build_timing("第一句。第二句。", 4.0, boundaries)

    assert timing.source == "tts"
    assert timing.cues[0].end == 2.0
    assert timing.cues[1].start == 2.0


def test_build_timing_clamps_negative_boundary_to_zero() -> None:
    boundaries = [SpeechBoundary(-1.0, 1.5, "第一句。")]

    timing = build_timing("第一句。", 3.0, boundaries)

    assert timing.source == "tts"
    assert timing.cues[0].start == 0.0
    assert timing.cues[0].end == 1.5


def test_build_timing_returns_none_source_without_duration_or_script() -> None:
    assert build_timing("内容。", 0).source == "none"
    assert build_timing("内容。", math.nan).source == "none"
    assert build_timing("", 10).source == "none"
    assert build_timing("内容。", 10).cues
