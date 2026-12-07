from __future__ import annotations

from app.gateway.stream import SSEEvent, encode_event, encode_sse


def test_encode_sse_frame():
    assert encode_sse("token", {"delta": "你"}) == 'event: token\ndata: {"delta":"你"}\n\n'


def test_encode_sse_frame_with_event_id():
    assert encode_sse("token", {"delta": "你"}, event_id="1-0") == (
        'id: 1-0\nevent: token\ndata: {"delta":"你"}\n\n'
    )


def test_encode_event_object():
    frame = encode_event(SSEEvent(event="done", data={"result_id": "x"}))
    assert frame.startswith("event: done\n")
    assert '{"result_id":"x"}' in frame
    assert frame.endswith("\n\n")
