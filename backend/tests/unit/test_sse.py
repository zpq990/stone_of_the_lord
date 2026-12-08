from __future__ import annotations

import pytest

from app.common import metrics
from app.common.sse import sse_response
from app.gateway.stream import SSEEvent, encode_event, encode_sse


def _active(kind: str = "unit_test") -> float:
    return metrics.REGISTRY.get_sample_value("stone_sse_active_connections", {"kind": kind}) or 0.0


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


async def test_sse_response_tracks_active_connections() -> None:
    async def source():
        yield "event: one\ndata: {}\n\n"
        yield "event: two\ndata: {}\n\n"

    response = sse_response(source(), kind="unit_test")
    iterator = response.body_iterator
    assert _active() == 0.0
    assert await anext(iterator) == "event: one\ndata: {}\n\n"
    assert _active() == 1.0
    await iterator.aclose()  # type: ignore[attr-defined]
    assert _active() == 0.0


async def test_sse_response_decrements_when_source_raises() -> None:
    async def failing():
        yield "event: meta\ndata: {}\n\n"
        raise RuntimeError("stream broke")

    response = sse_response(failing(), kind="unit_test_error")
    iterator = response.body_iterator
    assert await anext(iterator) == "event: meta\ndata: {}\n\n"
    with pytest.raises(RuntimeError):
        await anext(iterator)
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_sse_active_connections", {"kind": "unit_test_error"}
        )
        or 0.0
    ) == 0.0
