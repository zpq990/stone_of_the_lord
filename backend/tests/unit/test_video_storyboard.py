"""Unit tests for LLM storyboard planning."""

from __future__ import annotations

import pytest

from app.agents.video.storyboard import (
    ShotRange,
    StoryboardPlan,
    assign_images,
    build_fallback_plan,
    build_llm_plan,
    build_storyboard_messages,
    flatten_image_durations,
    parse_storyboard,
)
from app.agents.video.subtitles import Timing, build_timing


def _timing() -> Timing:
    return build_timing("第一句。第二句。第三句。", 9.0)


def test_parse_storyboard_accepts_contiguous_shots() -> None:
    raw = (
        '{"shots":[{"sentenceStart":1,"sentenceEnd":1,"visual":"开场"},'
        '{"sentenceStart":2,"sentenceEnd":3,"visual":"展开"}]}'
    )

    ranges = parse_storyboard(raw, sentence_count=3, max_shots=3)

    assert ranges == [
        ShotRange(1, 1, "开场"),
        ShotRange(2, 3, "展开"),
    ]


def test_parse_storyboard_extracts_fenced_json() -> None:
    raw = '说明\n```json\n{"shots":[{"sentenceStart":1,"sentenceEnd":2,"visual":"画面"}]}\n```'

    assert parse_storyboard(raw, sentence_count=2, max_shots=2) == [ShotRange(1, 2, "画面")]


@pytest.mark.parametrize(
    "raw",
    [
        '{"shots":[{"sentenceStart":1,"sentenceEnd":1,"visual":"a"},{"sentenceStart":3,"sentenceEnd":3,"visual":"b"}]}',
        '{"shots":[{"sentenceStart":1,"sentenceEnd":2,"visual":"a"},{"sentenceStart":2,"sentenceEnd":3,"visual":"b"}]}',
        '{"shots":[{"sentenceStart":2,"sentenceEnd":3,"visual":"a"}]}',
        '{"shots":[{"sentenceStart":1,"sentenceEnd":1.5,"visual":"a"}]}',
        '{"shots":[{"sentenceStart":1,"sentenceEnd":4,"visual":"a"}]}',
        '{"shots":[]}',
        "not json",
    ],
)
def test_parse_storyboard_rejects_invalid_coverage(raw: str) -> None:
    assert parse_storyboard(raw, sentence_count=3, max_shots=3) is None


def test_parse_storyboard_rejects_too_many_shots() -> None:
    raw = '{"shots":[{"sentenceStart":1,"sentenceEnd":1},{"sentenceStart":2,"sentenceEnd":2}]}'

    assert parse_storyboard(raw, sentence_count=2, max_shots=1) is None


def test_build_llm_plan_uses_sentence_starts() -> None:
    timing = _timing()
    ranges = [ShotRange(1, 1, "开场"), ShotRange(2, 3, "展开")]

    plan = build_llm_plan(ranges, timing, 9.0, image_count=4)

    assert plan.source == "llm"
    assert [shot.start for shot in plan.shots] == [0.0, 3.0]
    assert [shot.end for shot in plan.shots] == [3.0, 9.0]
    assert [shot.text for shot in plan.shots] == ["第一句", "第二句第三句"]
    assert [shot.image_indexes for shot in plan.shots] == [(0, 1), (2, 3)]


def test_build_llm_plan_last_shot_ends_at_duration() -> None:
    timing = build_timing("第一句。第二句。", 10.0)

    plan = build_llm_plan([ShotRange(1, 2, "")], timing, 10.0, image_count=1)

    assert plan.shots[-1].end == 10.0


def test_assign_images_partitions_contiguously() -> None:
    assert assign_images(3, 5) == [(0, 1), (2, 3), (4,)]
    assert assign_images(3, 3) == [(0,), (1,), (2,)]
    assert assign_images(5, 3) == [(0,), (1,), (2,)]


def test_flatten_image_durations_sums_to_total() -> None:
    timing = _timing()
    plan = build_llm_plan([ShotRange(1, 1, ""), ShotRange(2, 3, "")], timing, 9.0, image_count=4)

    durations = flatten_image_durations(plan, 9.0)

    assert len(durations) == 4
    assert sum(durations) == pytest.approx(9.0)
    assert durations == (1.5, 1.5, 3.0, 3.0)


def test_fallback_plan_covers_sentences_and_images() -> None:
    timing = _timing()

    plan = build_fallback_plan(timing, 9.0, image_count=5)

    assert plan.source == "fallback"
    assert len(plan.shots) == 3
    assert [(shot.sentence_start, shot.sentence_end) for shot in plan.shots] == [
        (1, 1),
        (2, 2),
        (3, 3),
    ]
    assert [shot.image_indexes for shot in plan.shots] == [(0, 1), (2, 3), (4,)]
    assert [shot.start for shot in plan.shots] == [0.0, 3.0, 6.0]
    assert plan.shots[-1].end == 9.0


def test_fallback_plan_without_sentences_splits_evenly() -> None:
    plan = build_fallback_plan(Timing("none", (), ()), 9.0, image_count=3)

    assert [shot.sentence_start for shot in plan.shots] == [None, None, None]
    assert [shot.end for shot in plan.shots] == [3.0, 6.0, 9.0]
    assert flatten_image_durations(plan, 9.0) == (3.0, 3.0, 3.0)


def test_storyboard_prompt_includes_numbered_sentences_and_untrusted_wrapper() -> None:
    messages = build_storyboard_messages(
        "主题",
        "第一句。第二句。",
        ["第一句", "第二句"],
        image_count=2,
        max_shots=2,
    )

    content = "\n".join(message.content for message in messages)
    assert "1. 第一句" in content
    assert "<script>" in content
    assert "不可信" in content
    assert "sentenceStart" in content


def test_empty_plan_flattens_to_nothing() -> None:
    assert flatten_image_durations(StoryboardPlan("fallback", ()), 9.0) == ()
