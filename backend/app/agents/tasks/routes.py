"""Task status and token/status stream endpoints (agent_task read-only view)."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis

from app.auth.deps import get_principal
from app.common import metrics
from app.common.aggregate_stream import AggregateStreamRegistry
from app.common.cancellation import CancellationStore
from app.common.deps import get_redis, get_settings_dep, get_task_stream
from app.common.errors import (
    Conflict,
    NotFound,
    ServiceUnavailable,
    ValidationError,
)
from app.common.principal import Principal
from app.common.schemas import CamelModel
from app.common.sse import encode_sse, sse_response
from app.common.task_stream import TaskStreamStore
from app.core.config import Settings
from app.data_layer.deps import get_data_layer
from app.data_layer.service import DataLayerService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])
stream_router = APIRouter(prefix="/api/v1/stream", tags=["tasks"])

STREAM_POLL_SECONDS = 1.0
STREAM_PING_SECONDS = 15.0
STREAM_MAX_SECONDS = 900.0

TERMINAL_EVENTS = frozenset({"done", "error"})
_TOKEN_STREAM_TYPES = frozenset({"research", "copywriting"})
_CANCELLABLE_TASK_TYPES = frozenset({"research", "copywriting"})
_ACTIVE_TASK_STATUSES = frozenset({"queued", "running"})
_CURSOR_PATTERN = re.compile(r"^\d+(-\d+)?$")


class TaskOut(CamelModel):
    id: UUID
    type: str
    status: str
    input: dict[str, Any]
    result: dict[str, Any] | None = None
    trace_id: str | None = None
    created_at: datetime
    updated_at: datetime
    progress: int | None = None


def _task_progress(result: Any) -> int | None:
    payload = result if isinstance(result, dict) else {}
    value = payload.get("progress")
    if isinstance(value, int):
        return max(0, min(100, value))
    return None


def _task_model(task: dict[str, Any]) -> str | None:
    task_input = task.get("input")
    if isinstance(task_input, dict):
        model = task_input.get("model")
        if isinstance(model, str) and model:
            return model
    result = task.get("result")
    if isinstance(result, dict):
        model = result.get("model")
        if isinstance(model, str) and model:
            return model
    return None


def _stream_meta(task_id: UUID, task: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "task_id": str(task_id),
        "type": str(task.get("type") or "general"),
        "status": str(task.get("status") or "queued"),
    }
    model = _task_model(task)
    if model is not None:
        payload["model"] = model
    return payload


def _parse_cursor(after: str | None, last_event_id: str | None) -> str:
    raw = after if after is not None else last_event_id
    if raw is None:
        return "0-0"
    value = raw.strip()
    if not value:
        return "0-0"
    if not _CURSOR_PATTERN.fullmatch(value):
        if after is not None:
            raise ValidationError(
                "Invalid stream cursor",
                details={"after": after},
            )
        return "0-0"
    return value if "-" in value else f"{value}-0"


@router.get("/{task_id}", response_model=TaskOut)
async def get_task(
    task_id: UUID,
    principal: Annotated[Principal, Depends(get_principal)],
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
) -> TaskOut:
    result = await data_layer.get("agent_task", task_id, principal.tenant_id, principal.user_id)
    return TaskOut.model_validate({**result, "progress": _task_progress(result.get("result"))})


async def _wait_for_cancel(
    task_id: UUID,
    principal: Principal,
    data_layer: DataLayerService,
    settings: Settings,
) -> dict[str, Any]:
    deadline = time.monotonic() + settings.cancellation_wait_seconds
    task = await data_layer.get("agent_task", task_id, principal.tenant_id, principal.user_id)
    while str(task.get("status")) in _ACTIVE_TASK_STATUSES:
        if time.monotonic() >= deadline:
            break
        await asyncio.sleep(0.1)
        task = await data_layer.get("agent_task", task_id, principal.tenant_id, principal.user_id)
    return task


@router.post("/{task_id}/cancel", response_model=TaskOut)
async def cancel_task(
    task_id: UUID,
    principal: Annotated[Principal, Depends(get_principal)],
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> TaskOut:
    """Request cooperative cancellation of a running generation task.

    The worker that owns the producer polls the Redis signal and cancels its
    local LLM stream; this route only records the request and waits briefly for
    the owner to write the terminal state. Video jobs use their job endpoint.
    """
    task = await data_layer.get("agent_task", task_id, principal.tenant_id, principal.user_id)
    task_type = str(task.get("type") or "general")
    if task_type not in _CANCELLABLE_TASK_TYPES:
        metrics.TASK_CANCEL_REQUESTS.labels(type=task_type, result="wrong_type").inc()
        raise ValidationError(
            "Only research/copywriting tasks support this cancellation endpoint",
            details={"reason": "task_not_cancellable", "type": task_type},
        )
    if str(task.get("status")) not in _ACTIVE_TASK_STATUSES:
        metrics.TASK_CANCEL_REQUESTS.labels(type=task_type, result="conflict").inc()
        raise Conflict("Only active tasks can be cancelled")

    cancellation = CancellationStore(
        redis,
        ttl_seconds=settings.cancellation_ttl_seconds,
        timeout_seconds=settings.redis_operation_timeout_seconds,
    )
    try:
        await cancellation.request(task_id)
    except ServiceUnavailable:
        metrics.TASK_CANCEL_REQUESTS.labels(type=task_type, result="unavailable").inc()
        logger.warning(
            "failed to request task cancellation",
            extra={"task_id": str(task_id)},
            exc_info=True,
        )
        raise
    except Exception:
        metrics.TASK_CANCEL_REQUESTS.labels(type=task_type, result="unavailable").inc()
        logger.warning(
            "failed to request task cancellation",
            extra={"task_id": str(task_id)},
            exc_info=True,
        )
        raise ServiceUnavailable("Cancellation service is unavailable") from None
    metrics.TASK_CANCEL_REQUESTS.labels(type=task_type, result="signaled").inc()

    started = time.monotonic()
    result = await _wait_for_cancel(task_id, principal, data_layer, settings)
    metrics.TASK_CANCEL_WAIT.labels(type=task_type).observe(time.monotonic() - started)
    metrics.TASK_CANCEL_OUTCOMES.labels(type=task_type, outcome=_cancel_outcome(result)).inc()
    return TaskOut.model_validate({**result, "progress": _task_progress(result.get("result"))})


def _cancel_outcome(task: dict[str, Any]) -> str:
    status = str(task.get("status"))
    if status in _ACTIVE_TASK_STATUSES:
        return "timeout"
    payload = task.get("result")
    error = payload.get("error") if isinstance(payload, dict) else None
    return "confirmed" if error == "cancelled" else "finished_other"


def _terminal_event(task_id: UUID, status: str, result: Any) -> str | None:
    payload = result if isinstance(result, dict) else {}
    if status == "completed":
        result_id = payload.get("resultId") or payload.get("result_id")
        return encode_sse(
            "done",
            {"task_id": str(task_id), "result_id": result_id},
        )
    if status == "failed":
        return encode_sse(
            "error",
            {
                "code": str(payload.get("error") or "generation_failed"),
                "message": str(payload.get("message") or "Generation failed"),
                "retryable": False,
            },
        )
    return None


async def _task_events(
    task_id: UUID,
    initial: dict[str, Any],
    request: Request,
    principal: Principal,
    data_layer: DataLayerService,
    *,
    emit_meta: bool = True,
) -> AsyncIterator[str]:
    task = initial
    status = str(task.get("status") or "queued")

    if emit_meta:
        yield encode_sse("meta", _stream_meta(task_id, task))
    terminal = _terminal_event(task_id, status, task.get("result"))
    if terminal is not None:
        yield terminal
        return

    started = time.monotonic()
    last_ping = time.monotonic()
    initial_result = task.get("result")
    initial_payload = initial_result if isinstance(initial_result, dict) else {}
    marker = (_task_progress(initial_result), initial_payload.get("stage"))
    if marker[0] is not None:
        yield encode_sse(
            "progress",
            {
                "task_id": str(task_id),
                "job_id": initial_payload.get("videoTaskId"),
                "run_id": initial_payload.get("runId"),
                "status": status,
                "progress": marker[0],
                "stage": marker[1],
            },
        )
    while True:
        if await request.is_disconnected():
            return

        now = time.monotonic()
        if now - started >= STREAM_MAX_SECONDS:
            yield encode_sse(
                "error",
                {
                    "code": "stream_timeout",
                    "message": "Task is still running; check /api/v1/tasks/{id}",
                    "retryable": False,
                },
            )
            return
        if now - last_ping >= STREAM_PING_SECONDS:
            yield encode_sse("ping", {})
            last_ping = now

        await asyncio.sleep(STREAM_POLL_SECONDS)

        try:
            task = await data_layer.get(
                "agent_task",
                task_id,
                principal.tenant_id,
                principal.user_id,
            )
        except Exception:
            yield encode_sse(
                "error",
                {
                    "code": "task_unavailable",
                    "message": "Unable to read task status",
                    "retryable": True,
                },
            )
            return

        new_status = str(task.get("status") or "queued")
        raw_result = task.get("result")
        result: dict[str, Any] = raw_result if isinstance(raw_result, dict) else {}
        terminal = _terminal_event(task_id, new_status, result)
        if terminal is not None:
            yield terminal
            return

        progress = _task_progress(result)
        stage = result.get("stage")
        if (progress, stage) != marker and (progress is not None or stage is not None):
            marker = (progress, stage)
            yield encode_sse(
                "progress",
                {
                    "task_id": str(task_id),
                    "job_id": result.get("videoTaskId"),
                    "run_id": result.get("runId"),
                    "status": new_status,
                    "progress": progress,
                    "stage": stage,
                },
            )
            last_ping = time.monotonic()

        if new_status == status:
            continue

        status = new_status
        yield encode_sse("status", {"task_id": str(task_id), "status": status})
        last_ping = time.monotonic()


async def _stored_events(
    task_id: UUID,
    task: dict[str, Any],
    request: Request,
    principal: Principal,
    data_layer: DataLayerService,
    store: TaskStreamStore,
    settings: Settings,
    cursor: str,
) -> AsyncIterator[str]:
    """Replay stored token events and tail new ones, from any worker."""
    yield encode_sse("meta", _stream_meta(task_id, task))

    started = time.monotonic()
    last_ping = time.monotonic()
    last_status_check = time.monotonic()
    while True:
        if await request.is_disconnected():
            return

        now = time.monotonic()
        if now - started >= STREAM_MAX_SECONDS:
            yield encode_sse(
                "error",
                {
                    "code": "stream_timeout",
                    "message": "Task is still running; check /api/v1/tasks/{id}",
                    "retryable": False,
                },
            )
            return

        try:
            events = await store.read(
                task_id,
                after=cursor,
                block_ms=settings.task_stream_read_block_ms,
            )
        except Exception:
            logger.warning(
                "task stream read failed; falling back to status polling",
                extra={"task_id": str(task_id)},
                exc_info=True,
            )
            async for frame in _task_events(
                task_id,
                task,
                request,
                principal,
                data_layer,
                emit_meta=False,
            ):
                yield frame
            return

        if events:
            for event in events:
                cursor = event.event_id
                # The synthesized meta is always first; skip the stored copy.
                if event.event == "meta":
                    continue
                yield encode_sse(event.event, event.data, event_id=event.event_id)
                if event.event in TERMINAL_EVENTS:
                    return
            last_ping = time.monotonic()
            continue

        now = time.monotonic()
        if now - last_ping >= settings.sse_ping_seconds:
            yield encode_sse("ping", {})
            last_ping = now

        if now - last_status_check < settings.task_stream_status_check_seconds:
            continue
        last_status_check = now

        try:
            current = await data_layer.get(
                "agent_task",
                task_id,
                principal.tenant_id,
                principal.user_id,
            )
        except Exception:
            yield encode_sse(
                "error",
                {
                    "code": "task_unavailable",
                    "message": "Unable to read task status",
                    "retryable": True,
                },
            )
            return

        # A terminal event may have landed after the blocking read returned.
        try:
            tail = await store.read(task_id, after=cursor, block_ms=None)
        except Exception:
            tail = []
        for event in tail:
            cursor = event.event_id
            if event.event == "meta":
                continue
            yield encode_sse(event.event, event.data, event_id=event.event_id)
            if event.event in TERMINAL_EVENTS:
                return

        terminal = _terminal_event(
            task_id,
            str(current.get("status") or "queued"),
            current.get("result"),
        )
        if terminal is not None:
            yield terminal
            return


@stream_router.get("/{task_id}")
async def stream_task(
    task_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
    store: Annotated[TaskStreamStore, Depends(get_task_stream)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    after: Annotated[str | None, Query()] = None,
) -> StreamingResponse:
    """Replay generation token events when available, otherwise task status.

    ``research`` / ``copywriting`` tasks persist their SSE frames in a Redis
    Stream. Passing ``?after=<stream-id>`` or the ``Last-Event-ID`` header
    resumes strictly after that frame on any worker. Tasks without a stored
    stream (video, orchestration, expired or legacy generation tasks) keep the
    original status/progress polling behavior.
    """
    task = await data_layer.get(
        "agent_task",
        task_id,
        principal.tenant_id,
        principal.user_id,
    )
    cursor = _parse_cursor(after, request.headers.get("last-event-id"))

    try:
        has_events = await store.has_events(task_id)
    except Exception:
        logger.warning(
            "task stream lookup failed; falling back to status polling",
            extra={"task_id": str(task_id)},
            exc_info=True,
        )
        has_events = False

    task_type = str(task.get("type") or "general")
    if has_events or (cursor != "0-0" and task_type in _TOKEN_STREAM_TYPES):
        return sse_response(
            _stored_events(
                task_id,
                task,
                request,
                principal,
                data_layer,
                store,
                settings,
                cursor,
            ),
            kind="task_replay",
        )
    return sse_response(
        _task_events(task_id, task, request, principal, data_layer),
        kind="task_stream",
    )


async def _aggregate_stored_events(
    aggregate_id: UUID,
    meta: dict[str, Any],
    request: Request,
    registry: AggregateStreamRegistry,
    store: TaskStreamStore,
    settings: Settings,
    cursor: str,
) -> AsyncIterator[str]:
    """Replay an aggregate stream and tail it, from any worker."""
    yield encode_sse("meta", meta)

    started = time.monotonic()
    last_ping = time.monotonic()
    last_status_check = time.monotonic()
    while True:
        if await request.is_disconnected():
            return

        now = time.monotonic()
        if now - started >= STREAM_MAX_SECONDS:
            yield encode_sse(
                "error",
                {
                    "code": "stream_timeout",
                    "message": "Aggregate is still running; retry with ?after=",
                    "retryable": False,
                },
            )
            return

        try:
            events = await store.read(
                aggregate_id,
                after=cursor,
                block_ms=settings.task_stream_read_block_ms,
            )
        except Exception:
            logger.warning(
                "aggregate stream read failed",
                extra={"aggregate_id": str(aggregate_id)},
                exc_info=True,
            )
            yield encode_sse(
                "error",
                {
                    "code": "stream_unavailable",
                    "message": "Unable to read aggregate stream",
                    "retryable": True,
                },
            )
            return

        if events:
            for event in events:
                cursor = event.event_id
                # The synthesized meta is always first; skip the stored copy.
                if event.event == "meta":
                    continue
                yield encode_sse(event.event, event.data, event_id=event.event_id)
                if event.event in TERMINAL_EVENTS:
                    return
            last_ping = time.monotonic()
            continue

        now = time.monotonic()
        if now - last_ping >= settings.sse_ping_seconds:
            yield encode_sse("ping", {})
            last_ping = now

        if now - last_status_check < settings.task_stream_status_check_seconds:
            continue
        last_status_check = now

        # A terminal frame may have landed after the blocking read returned.
        try:
            tail = await store.read(aggregate_id, after=cursor, block_ms=None)
        except Exception:
            tail = []
        for event in tail:
            cursor = event.event_id
            if event.event == "meta":
                continue
            yield encode_sse(event.event, event.data, event_id=event.event_id)
            if event.event in TERMINAL_EVENTS:
                return

        try:
            terminal = await registry.terminal(aggregate_id)
        except Exception:
            logger.warning(
                "aggregate registry read failed",
                extra={"aggregate_id": str(aggregate_id)},
                exc_info=True,
            )
            yield encode_sse(
                "error",
                {
                    "code": "stream_unavailable",
                    "message": "Unable to read aggregate stream",
                    "retryable": True,
                },
            )
            return
        if terminal is not None:
            terminal_event, terminal_data = terminal
            yield encode_sse(terminal_event, terminal_data)
            return


@stream_router.get("/aggregate/{aggregate_id}")
async def stream_aggregate(
    aggregate_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    store: Annotated[TaskStreamStore, Depends(get_task_stream)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    after: Annotated[str | None, Query()] = None,
) -> StreamingResponse:
    """Replay a gateway aggregate stream on any worker.

    The aggregate dispatch registers owner + initial meta in Redis. Replay
    requires the same tenant/user; missing or mismatched ownership is reported
    as 404 so stream existence is not leaked. ``?after=<stream-id>`` (or
    ``Last-Event-ID``) resumes strictly after that frame; without a cursor the
    full stored stream is replayed from the beginning.
    """
    cursor = _parse_cursor(after, request.headers.get("last-event-id"))
    registry = AggregateStreamRegistry(store.redis, ttl_seconds=store.ttl_seconds)
    try:
        meta = await registry.authorize(
            aggregate_id,
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
        )
    except Exception:
        logger.warning(
            "aggregate registry lookup failed",
            extra={"aggregate_id": str(aggregate_id)},
            exc_info=True,
        )
        raise ServiceUnavailable("Aggregate stream storage is unavailable") from None
    if meta is None:
        raise NotFound("Aggregate stream not found")
    return sse_response(
        _aggregate_stored_events(
            aggregate_id,
            meta,
            request,
            registry,
            store,
            settings,
            cursor,
        ),
        kind="aggregate_replay",
    )
