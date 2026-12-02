from __future__ import annotations

from stone_cli.sse import iter_sse


def test_iter_sse_parses_frames():
    lines = [
        "event: meta",
        'data: {"task_id":"t1"}',
        "",
        "event: token",
        'data: {"delta":"你"}',
        "",
        'data: {"delta":"好"}',
        "",
    ]
    frames = list(iter_sse(lines))
    assert [frame.event for frame in frames] == ["meta", "token", "message"]
    assert frames[0].data["task_id"] == "t1"
    assert frames[1].data["delta"] == "你"


def test_iter_sse_ignores_comments_and_flushes_tail():
    frames = list(iter_sse([": ping", "event: token", 'data: {"delta":"x"}']))
    assert len(frames) == 1
    assert frames[0].data["delta"] == "x"


def test_iter_sse_invalid_json_is_kept_raw():
    frames = list(iter_sse(["data: not-json", ""]))
    assert frames[0].data == {"raw": "not-json"}
