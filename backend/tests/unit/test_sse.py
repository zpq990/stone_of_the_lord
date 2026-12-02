from __future__ import annotations

from app.gateway.stream import SSEEvent, encode_event, encode_sse


def test_encode_sse_frame():
    assert encode_sse("token", {"delta": "你"}) == 'event: token\ndata: {"delta":"你"}\n\n'


def test_encode_event_object():
    frame = encode_event(SSEEvent(event="done", data={"result_id": "x"}))
    assert frame.startswith("event: done\n")
    assert '{"result_id":"x"}' in frame
    assert frame.endswith("\n\n")
