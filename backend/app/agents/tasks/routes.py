"""Task status and status-stream endpoints (agent_task read-only view)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.auth.deps import get_principal
from app.common.principal import Principal
from app.common.schemas import CamelModel
from app.common.sse import encode_sse, sse_response
from app.data_layer.deps import get_data_layer
from app.data_layer.service import DataLayerService

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])
stream_router = APIRouter(prefix="/api/v1/stream", tags=["tasks"])

STREAM_POLL_SECONDS = 1.0
STREAM_PING_SECONDS = 15.0
STREAM_MAX_SECONDS = 900.0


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


@router.get("/{task_id}", response_model=TaskOut)
async def get_task(
    task_id: UUID,
    principal: Annotated[Principal, Depends(get_principal)],
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
) -> TaskOut:
    result = await data_layer.get("agent_task", task_id, principal.tenant_id, principal.user_id)
    return TaskOut.model_validate({**result, "progress": _task_progress(result.get("result"))})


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
) -> AsyncIterator[str]:
    task = initial
    status = str(task.get("status") or "queued")
    task_type = str(task.get("type") or "general")

    yield encode_sse(
        "meta",
        {
            "task_id": str(task_id),
            "type": task_type,
            "status": status,
        },
    )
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


@stream_router.get("/{task_id}")
async def stream_task(
    task_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
) -> StreamingResponse:
    """Stream task status changes (meta/status/ping/done/error).

    The task is checked before the stream opens so 404 / cross-user access
    stays a normal JSON error. Tokens are not replayed; this is a progress
    stream for asynchronous tasks.
    """
    task = await data_layer.get(
        "agent_task",
        task_id,
        principal.tenant_id,
        principal.user_id,
    )
    return sse_response(_task_events(task_id, task, request, principal, data_layer))
