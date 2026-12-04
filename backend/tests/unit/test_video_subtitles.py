"""Unit tests for ASS subtitle generation from video scripts."""

from __future__ import annotations

import itertools
import math
from pathlib import Path

import pytest

from app.agents.video.subtitles import (
    Cue,
    _ass_time,
    build_cues,
    clean_script,
    split_script,
    write_ass,
)


def test_clean_script_removes_markdown_but_keeps_text() -> None:
    assert clean_script("# 标题\n**正文** `代码`") == "标题\n正文 代码"


def test_split_script_strips_markdown_and_splits_sentences() -> None:
    script = "# 标题\n- 第一句。第二句！\n**第三句**；第四句"
    assert split_script(script) == ["标题", "第一句", "第二句", "第三句", "第四句"]


def test_split_script_splits_long_sentences_by_comma() -> None:
    chunks = split_script("这是第一段内容，这是第二段内容，这是第三段内容。", max_chars=10)
    assert chunks
    assert all(len(chunk) <= 10 for chunk in chunks)
    assert "".join(chunks).replace("，", "") == "这是第一段内容这是第二段内容这是第三段内容"


def test_split_script_hard_splits_without_punctuation() -> None:
    chunks = split_script("abcdefghijklmnop", max_chars=6)
    assert chunks == ["abcdef", "ghijkl", "mnop"]


def test_split_script_returns_empty_for_blank_input() -> None:
    assert split_script("") == []
    assert split_script("   \n\n ```code``` \n") == []
    with pytest.raises(ValueError):
        split_script("内容", max_chars=3)


def test_build_cues_distributes_by_character_count() -> None:
    cues = build_cues("第一句。第二句。第三句。", 9.0)
    assert [cue.text for cue in cues] == ["第一句", "第二句", "第三句"]
    assert cues[0].start == 0.0
    assert cues[-1].end == 9.0
    for previous, current in itertools.pairwise(cues):
        assert previous.end == current.start
        assert current.end > current.start


def test_build_cues_returns_empty_for_invalid_duration_or_script() -> None:
    assert build_cues("内容。", 0) == []
    assert build_cues("内容。", -1) == []
    assert build_cues("内容。", math.nan) == []
    assert build_cues("", 10) == []


def test_write_ass_contains_header_style_and_escaped_dialogue(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "subtitles.ass"
    cues = [
        Cue(start=0.0, end=1.5, text="你好{世界}\\测试"),
        Cue(start=1.5, end=3.0, text="第二行\n换行"),
    ]

    write_ass(cues, path, width=1280, height=720, font="Microsoft YaHei")

    content = path.read_text(encoding="utf-8")
    assert "[Script Info]" in content
    assert "PlayResX: 1280" in content
    assert "PlayResY: 720" in content
    assert "[V4+ Styles]" in content
    assert "Microsoft YaHei,29" in content
    assert "Dialogue: 0,0:00:00.00,0:00:01.50,Default,,0,0,0,,你好（世界）＼测试" in content
    assert r"第二行\N换行" in content


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0.0, "0:00:00.00"),
        (1.5, "0:00:01.50"),
        (61.25, "0:01:01.25"),
        (3661.004, "1:01:01.00"),
    ],
)
def test_ass_time_format(seconds: float, expected: str) -> None:
    assert _ass_time(seconds) == expected
