"""Merge independent Agent token streams into one tagged SSE connection."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any

from app.agents.generation import close_stream
from app.common.aggregate_stream import AggregateStreamRegistry
from app.common.errors import ValidationError
from app.common.sse import encode_sse, parse_sse_frame
from app.common.task_stream import TaskStreamStore

logger = logging.getLogger(__name__)

STREAMABLE_INTENTS = frozenset({"research", "copywriting"})
_TERMINAL_EVENTS = frozenset({"done", "error"})
_TTL_REFRESH_EVENTS = frozenset({"meta", "stream_done", "stream_error", "done", "error"})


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


def aggregate_meta(children: list[AggregateChild], aggregate_id: str | None) -> dict[str, Any]:
    """Build the first aggregate frame, optionally exposing the replay id."""
    payload: dict[str, Any] = {"mode": "aggregate"}
    if aggregate_id is not None:
        payload["aggregate_id"] = aggregate_id
    payload["streams"] = [_meta(child) for child in children]
    return payload


async def merge_streams(
    children: list[AggregateChild],
    *,
    ping_seconds: float,
    aggregate_id: str | None = None,
) -> AsyncIterator[str]:
    """Fan multiple SSE streams into one, tagging every child frame.

    The merger keeps at most one pending ``anext`` per child. That bounds the
    per-child buffering to a single frame and avoids reader tasks plus an
    intermediate queue. Child ``done``/``error`` frames are converted to
    ``stream_done``/``stream_error``; only the final aggregate frame is a
    top-level ``done``.
    """
    yield encode_sse("meta", aggregate_meta(children, aggregate_id))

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


class AggregateStreamRelay:
    """Decouple the merged aggregate stream from one HTTP response.

    The producer keeps consuming child streams even after the HTTP client
    disconnects, appends every non-ping frame to ``TaskStreamStore`` and records
    the terminal frame in ``AggregateStreamRegistry``. A replay endpoint on any
    worker can then read the stored frames and synthesize the terminal frame
    when it is only present in the registry.

    Frames are still forwarded through an in-memory queue for the live client,
    so the common path keeps the same latency as direct merging.
    """

    def __init__(
        self,
        *,
        source: AsyncIterator[str],
        aggregate_id: str,
        store: TaskStreamStore,
        registry: AggregateStreamRegistry,
        tasks: set[asyncio.Task[None]],
        ping_seconds: float,
    ) -> None:
        self.source = source
        self.aggregate_id = aggregate_id
        self.store = store
        self.registry = registry
        self.tasks = tasks
        self.ping_seconds = ping_seconds
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._consumer_active = False
        self._started = False
        self._write_warning = False

    async def events(self) -> AsyncIterator[str]:
        """Yield live frames; closing this consumer leaves the producer running."""
        if not self._started:
            self._started = True
            self._consumer_active = True
            task = asyncio.create_task(
                self._produce(), name=f"aggregate-stream:{self.aggregate_id}"
            )
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        try:
            while True:
                try:
                    item = await asyncio.wait_for(self._queue.get(), timeout=self.ping_seconds)
                except TimeoutError:
                    yield encode_sse("ping", {})
                    continue
                if item is None:
                    return
                yield item
        finally:
            self._consumer_active = False
            while True:
                try:
                    self._queue.get_nowait()
                except asyncio.QueueEmpty:
                    break

    def _forward(self, chunk: str) -> None:
        if self._consumer_active:
            self._queue.put_nowait(chunk)

    async def _produce(self) -> None:
        terminal = False
        index = 0
        try:
            async for chunk in self.source:
                parsed = parse_sse_frame(chunk)
                if parsed is None:
                    self._forward(chunk)
                    continue
                event, payload = parsed
                if event == "ping":
                    self._forward(chunk)
                    continue

                refresh = event in _TTL_REFRESH_EVENTS or (index > 0 and index % 500 == 0)
                event_id = await self._store_event(event, payload, refresh=refresh)
                if refresh:
                    await self._touch()
                self._forward(encode_sse(event, payload, event_id=event_id))
                index += 1

                if event in _TERMINAL_EVENTS:
                    terminal = True
                    await self._mark_terminal(event, payload)
                    break

            if not terminal:
                payload = {
                    "code": "aggregate_stream_incomplete",
                    "message": "Aggregate stream ended unexpectedly",
                    "retryable": False,
                }
                event_id = await self._store_event("error", payload, refresh=True)
                await self._touch()
                await self._mark_terminal("error", payload)
                self._forward(encode_sse("error", payload, event_id=event_id))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning(
                "aggregate stream relay failed",
                extra={"aggregate_id": self.aggregate_id},
                exc_info=True,
            )
            payload = {
                "code": "aggregate_stream_incomplete",
                "message": "Aggregate stream failed",
                "retryable": False,
            }
            event_id = await self._store_event("error", payload, refresh=True)
            await self._touch()
            await self._mark_terminal("error", payload)
            self._forward(encode_sse("error", payload, event_id=event_id))
        finally:
            await close_stream(self.source)
            if self._consumer_active:
                self._queue.put_nowait(None)

    async def _store_event(
        self, event: str, payload: dict[str, Any], *, refresh: bool
    ) -> str | None:
        try:
            return await self.store.append(
                self.aggregate_id,
                event,
                payload,
                refresh_ttl=refresh,
            )
        except Exception:
            if not self._write_warning:
                self._write_warning = True
                logger.warning(
                    "aggregate stream append failed; continuing without replay",
                    extra={"aggregate_id": self.aggregate_id},
                    exc_info=True,
                )
            return None

    async def _touch(self) -> None:
        try:
            await self.registry.touch(self.aggregate_id)
        except Exception:
            logger.warning(
                "aggregate stream registry refresh failed",
                extra={"aggregate_id": self.aggregate_id},
                exc_info=True,
            )

    async def _mark_terminal(self, event: str, payload: dict[str, Any]) -> None:
        try:
            await self.registry.mark_terminal(self.aggregate_id, event, payload)
        except Exception:
            logger.warning(
                "aggregate stream terminal frame could not be recorded",
                extra={"aggregate_id": self.aggregate_id},
                exc_info=True,
            )
