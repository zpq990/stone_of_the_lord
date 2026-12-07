from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import fakeredis.aioredis
import pytest

from app.agents.generation import acquire_generation_slots
from app.common.errors import RateLimited, ValidationError
from app.common.sse import encode_sse, parse_sse_frame
from app.orchestration.aggregate import (
    AggregateChild,
    aggregate_meta,
    merge_streams,
    validate_intents,
)


async def _collect(
    children: list[AggregateChild], *, ping_seconds: float = 1.0
) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    async for chunk in merge_streams(children, ping_seconds=ping_seconds):
        parsed = parse_sse_frame(chunk)
        if parsed is not None:
            frames.append(parsed)
    return frames


def _child(
    stream_id: str,
    stream: AsyncIterator[str] | None,
    *,
    status: str = "running",
    error: dict[str, Any] | None = None,
) -> AggregateChild:
    return AggregateChild(
        stream_id=stream_id,
        agent=stream_id,
        task_id=f"task-{stream_id}",
        model="mock",
        stream=stream,
        status=status,
        error=error,
    )


async def _completed_stream(stream_id: str, delta: str) -> AsyncIterator[str]:
    yield encode_sse("token", {"delta": delta, "index": 0})
    yield encode_sse(
        "done",
        {
            "task_id": f"task-{stream_id}",
            "result_id": f"result-{stream_id}",
            "finish_reason": "stop",
        },
    )


async def _failed_stream(code: str = "upstream_error") -> AsyncIterator[str]:
    yield encode_sse("token", {"delta": "partial", "index": 0})
    yield encode_sse(
        "error",
        {"code": code, "message": "boom", "retryable": True},
    )


def test_validate_intents_normalizes_and_rejects() -> None:
    assert validate_intents(None, [" Copywriting ", "RESEARCH"]) == [
        "copywriting",
        "research",
    ]
    with pytest.raises(ValidationError):
        validate_intents("research", ["research", "copywriting"])
    with pytest.raises(ValidationError):
        validate_intents(None, ["research"])
    with pytest.raises(ValidationError):
        validate_intents(None, ["research", "research"])
    with pytest.raises(ValidationError):
        validate_intents(None, ["research", "query"])


def test_aggregate_meta_includes_id_only_when_provided() -> None:
    children = [_child("research", None, status="failed")]

    without_id = aggregate_meta(children, None)
    assert "aggregate_id" not in without_id
    assert without_id["mode"] == "aggregate"

    with_id = aggregate_meta(children, "agg-1")
    assert with_id["aggregate_id"] == "agg-1"
    assert with_id["streams"][0]["stream_id"] == "research"


async def test_merges_two_completed_streams() -> None:
    frames = await _collect(
        [
            _child("research", _completed_stream("research", "A")),
            _child("copywriting", _completed_stream("copywriting", "B")),
        ]
    )

    assert frames[0][0] == "meta"
    streams = frames[0][1]["streams"]
    assert {item["stream_id"] for item in streams} == {"research", "copywriting"}
    assert all(item["task_id"] for item in streams)

    tokens = {
        payload["stream_id"]: payload["delta"] for event, payload in frames if event == "token"
    }
    assert tokens == {"research": "A", "copywriting": "B"}

    stream_done = [payload for event, payload in frames if event == "stream_done"]
    assert {item["result_id"] for item in stream_done} == {
        "result-research",
        "result-copywriting",
    }

    done = [payload for event, payload in frames if event == "done"]
    assert len(done) == 1
    assert done[0]["status"] == "completed"
    assert not [event for event, _ in frames if event == "stream_error"]


async def test_partial_failure_keeps_other_stream() -> None:
    frames = await _collect(
        [
            _child("research", _completed_stream("research", "A")),
            _child("copywriting", _failed_stream()),
        ]
    )

    assert [payload for event, payload in frames if event == "stream_done"]
    errors = [payload for event, payload in frames if event == "stream_error"]
    assert len(errors) == 1
    assert errors[0]["stream_id"] == "copywriting"
    assert errors[0]["code"] == "upstream_error"

    done = [payload for event, payload in frames if event == "done"]
    assert done[0]["status"] == "partial"


async def test_all_failed_streams_finish_with_done() -> None:
    frames = await _collect(
        [
            _child("research", _failed_stream()),
            _child("copywriting", _failed_stream("upstream_timeout")),
        ]
    )

    assert len([event for event, _ in frames if event == "stream_error"]) == 2
    done = [payload for event, payload in frames if event == "done"]
    assert len(done) == 1
    assert done[0]["status"] == "failed"


async def test_failed_to_start_child_is_reported_before_streams() -> None:
    frames = await _collect(
        [
            _child(
                "research",
                None,
                status="failed",
                error={
                    "code": "stream_start_failed",
                    "message": "Agent failed to start",
                    "retryable": False,
                },
            ),
            _child("copywriting", _completed_stream("copywriting", "B")),
        ]
    )

    assert frames[0][0] == "meta"
    meta = {item["stream_id"]: item for item in frames[0][1]["streams"]}
    assert meta["research"]["status"] == "failed"

    assert frames[1][0] == "stream_error"
    assert frames[1][1]["stream_id"] == "research"

    done = [payload for event, payload in frames if event == "done"]
    assert done[0]["status"] == "partial"


async def test_child_ping_is_forwarded() -> None:
    async def pinging() -> AsyncIterator[str]:
        yield encode_sse("ping", {})
        yield encode_sse(
            "done",
            {"task_id": "t", "result_id": "r", "finish_reason": "stop"},
        )

    frames = await _collect([_child("research", pinging())])
    assert [event for event, _ in frames].count("ping") == 1
    assert [event for event, _ in frames].count("done") == 1


async def test_stream_ending_without_terminal_frame_is_failed() -> None:
    async def incomplete() -> AsyncIterator[str]:
        yield encode_sse("token", {"delta": "A", "index": 0})

    frames = await _collect([_child("research", incomplete())])
    errors = [payload for event, payload in frames if event == "stream_error"]
    assert errors[0]["code"] == "stream_incomplete"
    done = [payload for event, payload in frames if event == "done"]
    assert done[0]["status"] == "failed"


async def test_internal_merge_error_still_emits_done(monkeypatch) -> None:
    async def stream() -> AsyncIterator[str]:
        yield encode_sse("token", {"delta": "A", "index": 0})

    def explode(chunk: str) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr("app.orchestration.aggregate.parse_sse_frame", explode)
    frames = await _collect([_child("research", stream())])

    done = [payload for event, payload in frames if event == "done"]
    assert len(done) == 1
    assert done[0]["status"] == "failed"
    assert done[0]["streams"][0]["status"] == "failed"
    assert done[0]["streams"][0]["error"]["code"] == "aggregate_failed"


async def test_cancel_closes_pending_child() -> None:
    closed = asyncio.Event()

    async def blocking() -> AsyncIterator[str]:
        try:
            yield encode_sse("token", {"delta": "A", "index": 0})
            await asyncio.Event().wait()
        finally:
            closed.set()

    merged = merge_streams(
        [_child("research", blocking())],
        ping_seconds=10.0,
    )
    assert await anext(merged) is not None
    parsed = parse_sse_frame(await anext(merged))
    assert parsed is not None and parsed[0] == "token"

    await merged.aclose()
    assert closed.is_set()


async def test_acquire_generation_slots_rolls_back_and_releases() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        with pytest.raises(RateLimited) as info:
            await acquire_generation_slots(redis, key="gen:test", limit=2, count=3)
        assert info.value.details == {"required": 3, "active": 0, "limit": 2}
        assert await redis.zcard("gen:test") == 0

        slots = await acquire_generation_slots(redis, key="gen:test", limit=2, count=2)
        assert await redis.zcard("gen:test") == 2
        await slots[0].release()
        assert await redis.zcard("gen:test") == 1
        await slots[1].release()
        assert await redis.zcard("gen:test") == 0
    finally:
        await redis.aclose()
