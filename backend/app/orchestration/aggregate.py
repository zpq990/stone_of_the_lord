"""Merge independent Agent token streams into one tagged SSE connection."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any

from app.agents.generation import close_stream
from app.common.errors import ValidationError
from app.common.sse import encode_sse, parse_sse_frame

logger = logging.getLogger(__name__)

STREAMABLE_INTENTS = frozenset({"research", "copywriting"})


def validate_intents(intent: str | None, intents: Sequence[str] | None) -> list[str]:
    """Validate and normalize an aggregate intent list."""
    if intent is not None:
        raise ValidationError(
            "Aggregate dispatch cannot set a single intent",
            details={"intent": intent, "allowed": ["intents"]},
        )
    normalized: list[str] = []
    for raw in intents or []:
        value = raw.strip().lower()
        if not value:
            continue
        if value not in STREAMABLE_INTENTS:
            raise ValidationError(
                "Aggregate supports streamable intents only",
                details={"intent": value, "allowed": sorted(STREAMABLE_INTENTS)},
            )
        if value in normalized:
            raise ValidationError(
                "Duplicate aggregate intent",
                details={"intent": value},
            )
        normalized.append(value)
    if len(normalized) < 2:
        raise ValidationError(
            "Aggregate requires at least two distinct intents",
            details={"intents": normalized, "allowed": sorted(STREAMABLE_INTENTS)},
        )
    return normalized


@dataclass
class AggregateChild:
    """One sub-stream in an aggregate dispatch.

    ``stream`` is ``None`` when the child failed before its stream started; the
    merger still reports it so the client sees a complete result set.
    """

    stream_id: str
    agent: str
    task_id: str | None = None
    model: str | None = None
    stream: AsyncIterator[str] | None = None
    status: str = "running"
    result_id: str | None = None
    error: dict[str, Any] | None = None


def _as_str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _fail(child: AggregateChild, code: str, message: str, *, retryable: bool = False) -> None:
    child.status = "failed"
    child.error = {"code": code, "message": message, "retryable": retryable}


def _meta(child: AggregateChild) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "stream_id": child.stream_id,
        "agent": child.agent,
        "task_id": child.task_id,
        "model": child.model,
        "status": child.status,
    }
    if child.error is not None:
        payload["error"] = child.error
    return payload


def _summary(child: AggregateChild) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "stream_id": child.stream_id,
        "agent": child.agent,
        "task_id": child.task_id,
        "result_id": child.result_id,
        "status": child.status,
    }
    if child.error is not None:
        payload["error"] = child.error
    return payload


def _overall_status(children: list[AggregateChild]) -> str:
    statuses = [child.status for child in children]
    if statuses and all(status == "completed" for status in statuses):
        return "completed"
    if any(status == "completed" for status in statuses):
        return "partial"
    return "failed"


def _stream_error(child: AggregateChild) -> dict[str, Any]:
    error = child.error or {
        "code": "internal_error",
        "message": "Agent failed",
        "retryable": False,
    }
    return {
        "stream_id": child.stream_id,
        "agent": child.agent,
        "task_id": child.task_id,
        **error,
    }


async def _next(stream: AsyncIterator[str]) -> str:
    return await stream.__anext__()


def _start_next(child: AggregateChild) -> asyncio.Task[str]:
    stream = child.stream
    assert stream is not None
    return asyncio.create_task(_next(stream))


async def _close_child(child: AggregateChild) -> None:
    stream = child.stream
    if stream is not None:
        await close_stream(stream)


async def merge_streams(
    children: list[AggregateChild], *, ping_seconds: float
) -> AsyncIterator[str]:
    """Fan multiple SSE streams into one, tagging every child frame.

    The merger keeps at most one pending ``anext`` per child. That bounds the
    per-child buffering to a single frame and avoids reader tasks plus an
    intermediate queue. Child ``done``/``error`` frames are converted to
    ``stream_done``/``stream_error``; only the final aggregate frame is a
    top-level ``done``.
    """
    yield encode_sse(
        "meta",
        {"mode": "aggregate", "streams": [_meta(child) for child in children]},
    )

    for child in children:
        if child.stream is None:
            if child.status == "running":
                _fail(child, "stream_start_failed", "Agent failed to start")
            yield encode_sse("stream_error", _stream_error(child))

    pending: dict[asyncio.Task[str], AggregateChild] = {}
    for child in children:
        if child.stream is not None:
            pending[_start_next(child)] = child

    try:
        while pending:
            done, _ = await asyncio.wait(
                set(pending),
                timeout=ping_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                yield encode_sse("ping", {})
                continue

            for task in done:
                child = pending.pop(task)
                try:
                    chunk = task.result()
                except StopAsyncIteration:
                    if child.status == "running":
                        _fail(
                            child,
                            "stream_incomplete",
                            "Agent stream ended unexpectedly",
                        )
                        yield encode_sse("stream_error", _stream_error(child))
                    await _close_child(child)
                    continue
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if child.status == "running":
                        _fail(child, "internal_error", "Agent stream failed")
                        yield encode_sse("stream_error", _stream_error(child))
                    await _close_child(child)
                    continue

                parsed = parse_sse_frame(chunk)
                if parsed is None:
                    pending[_start_next(child)] = child
                    continue

                event, payload = parsed
                if event == "token":
                    yield encode_sse(
                        "token",
                        {
                            "stream_id": child.stream_id,
                            "agent": child.agent,
                            **payload,
                        },
                    )
                    pending[_start_next(child)] = child
                elif event == "ping":
                    # Child pings fire after 15s of silence. Forwarding them
                    # keeps proxies alive without waiting for the loop timeout.
                    yield encode_sse("ping", {})
                    pending[_start_next(child)] = child
                elif event == "done":
                    child.status = "completed"
                    child.result_id = _as_str(payload.get("result_id")) or child.result_id
                    child.task_id = _as_str(payload.get("task_id")) or child.task_id
                    yield encode_sse(
                        "stream_done",
                        {
                            "stream_id": child.stream_id,
                            "agent": child.agent,
                            "task_id": child.task_id,
                            **payload,
                        },
                    )
                    await _close_child(child)
                elif event == "error":
                    _fail(
                        child,
                        str(payload.get("code") or "upstream_error"),
                        str(payload.get("message") or "Agent failed"),
                        retryable=bool(payload.get("retryable")),
                    )
                    child.task_id = _as_str(payload.get("task_id")) or child.task_id
                    yield encode_sse("stream_error", _stream_error(child))
                    await _close_child(child)
                else:
                    # ``meta`` and unknown frames are internal to the child.
                    pending[_start_next(child)] = child

        yield encode_sse(
            "done",
            {
                "mode": "aggregate",
                "status": _overall_status(children),
                "streams": [_summary(child) for child in children],
            },
        )
    except Exception:
        logger.exception("aggregate stream merge failed")
        for child in children:
            if child.status == "running":
                _fail(child, "aggregate_failed", "Aggregate merge failed")
        yield encode_sse(
            "done",
            {
                "mode": "aggregate",
                "status": _overall_status(children),
                "streams": [_summary(child) for child in children],
            },
        )
    finally:
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for child in children:
            if child.stream is not None:
                await _close_child(child)
