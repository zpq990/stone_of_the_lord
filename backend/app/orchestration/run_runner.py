"""In-process orchestration runner for data -> video runs."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.agents.video.schemas import VideoJobCreate
from app.agents.video.service import VideoService
from app.common.errors import AppError, LeaseLost, ServiceUnavailable
from app.common.pagination import PageParams
from app.common.principal import Principal
from app.common.shutdown import cancel_tasks
from app.core.config import Settings
from app.data_layer.registry import FilterSet
from app.data_layer.service import DataLayerService

logger = logging.getLogger(__name__)

_PROGRESS_START = 15
_PROGRESS_SCALE = 0.8
_PROGRESS_MAX = 95
_PROGRESS_MIN_DELTA = 5
_PROGRESS_MIN_SECONDS = 2.0
_TIMEOUT_EXTRA_SECONDS = 300.0
_AUTO_RETRY_LIMIT = 1
_RETRYABLE_CHILD_CODES = frozenset(
    {
        "video_render_failed",
        "video_script_failed",
        "video_tts_failed",
        "internal_error",
        "upstream_error",
        "upstream_timeout",
    }
)
_CANCEL_MESSAGE = "Orchestration cancelled by user"


class OrchestrationRunner:
    def __init__(
        self,
        *,
        settings: Settings,
        data_layer: DataLayerService,
        video_service: VideoService,
    ) -> None:
        self.settings = settings
        self.data_layer = data_layer
        self.video_service = video_service
        self._tasks: set[asyncio.Task[None]] = set()
        self._cancel_events: dict[UUID, asyncio.Event] = {}
        self._shutting_down = False

    def submit(
        self,
        principal: Principal,
        *,
        run_id: UUID,
        task_id: UUID,
        request: VideoJobCreate,
        data_context: str,
        card_data: dict[str, Any] | None,
        trace_id: str | None,
    ) -> None:
        if self._shutting_down:
            raise ServiceUnavailable(
                "Application is shutting down",
                details={"reason": "shutting_down"},
            )
        cancel_event = asyncio.Event()
        self._cancel_events[run_id] = cancel_event
        task = asyncio.create_task(
            self._run(
                principal,
                run_id=run_id,
                task_id=task_id,
                request=request,
                data_context=data_context,
                card_data=card_data,
                trace_id=trace_id,
                cancel_event=cancel_event,
            )
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def request_cancel(self, run_id: UUID) -> asyncio.Event | None:
        event = self._cancel_events.get(run_id)
        if event is None:
            return None
        event.set()
        return event

    async def wait_idle(self) -> None:
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def shutdown(self, *, timeout_seconds: float | None = None) -> None:
        self._shutting_down = True
        tasks = set(self._tasks)
        await cancel_tasks("orchestration runner", tasks, timeout_seconds)
        self._tasks.clear()

    async def _run(
        self,
        principal: Principal,
        *,
        run_id: UUID,
        task_id: UUID,
        request: VideoJobCreate,
        data_context: str,
        card_data: dict[str, Any] | None,
        trace_id: str | None,
        cancel_event: asyncio.Event,
    ) -> None:
        video_step_id: UUID | None = None
        started = time.monotonic()
        deadline = started + self.settings.video_render_timeout_seconds + _TIMEOUT_EXTRA_SECONDS
        last_progress = -1
        last_write = 0.0
        stage = "video_queued"
        completed = False
        attempts = 0
        video_job_id: UUID | None = None
        child_task_id: UUID | None = None
        try:
            video_step_id = await self._find_video_step(principal, run_id)
            now = datetime.now(UTC)
            await self._set_run(
                principal,
                run_id,
                {
                    "status": "running",
                    "progress": _PROGRESS_START,
                    "result": {"stage": stage, "progress": _PROGRESS_START},
                },
                trace_id=trace_id,
            )
            await self._set_task(
                principal,
                task_id,
                run_id,
                progress=_PROGRESS_START,
                stage=stage,
                trace_id=trace_id,
            )
            if video_step_id is not None:
                await self._set_step(
                    principal,
                    video_step_id,
                    {"status": "running", "progress": 0, "started_at": now},
                    trace_id=trace_id,
                )

            if cancel_event.is_set():
                await self._fail(
                    principal,
                    run_id,
                    task_id,
                    video_step_id,
                    code="cancelled",
                    message=_CANCEL_MESSAGE,
                    video_job_id=None,
                    child_task_id=None,
                    trace_id=trace_id,
                    attempts=attempts,
                    stage="cancelled",
                )
                return

            video_job_id, child_task_id = await self._start_video_job(
                principal,
                run_id=run_id,
                task_id=task_id,
                video_step_id=video_step_id,
                request=request,
                data_context=data_context,
                card_data=card_data,
                trace_id=trace_id,
                attempts=attempts,
            )
            if cancel_event.is_set():
                await self._cancel_run(
                    principal,
                    run_id,
                    task_id,
                    video_step_id,
                    video_job_id=video_job_id,
                    child_task_id=child_task_id,
                    attempts=attempts,
                    trace_id=trace_id,
                )
                return

            while True:
                await asyncio.sleep(self.settings.orchestration_poll_seconds)
                if cancel_event.is_set():
                    await self._cancel_run(
                        principal,
                        run_id,
                        task_id,
                        video_step_id,
                        video_job_id=video_job_id,
                        child_task_id=child_task_id,
                        attempts=attempts,
                        trace_id=trace_id,
                    )
                    return
                run = await self.data_layer.get(
                    "orchestration_run",
                    run_id,
                    principal.tenant_id,
                    principal.user_id,
                )
                run_owner = run.get("owner_id")
                if str(run.get("status")) == "failed" or (
                    run_owner is not None and run_owner != self.settings.instance_id
                ):
                    # Another worker cancelled the run, or the lease moved on.
                    # Stop local child work before recording the terminal state.
                    await self._cancel_run(
                        principal,
                        run_id,
                        task_id,
                        video_step_id,
                        video_job_id=video_job_id,
                        child_task_id=child_task_id,
                        attempts=attempts,
                        trace_id=trace_id,
                    )
                    return
                now_mono = time.monotonic()
                video = await self.data_layer.get(
                    "video_task", video_job_id, principal.tenant_id, principal.user_id
                )
                child_task = await self._read_child_task(principal, child_task_id)
                raw_child_result = child_task.get("result")
                child_result: dict[str, Any] = (
                    raw_child_result if isinstance(raw_child_result, dict) else {}
                )
                child_status = str(video.get("status") or "running")
                child_progress = int(video.get("progress") or 0)
                new_stage = child_result.get("stage") or (
                    "video_queued" if child_status == "queued" else "video_running"
                )

                if child_status == "completed":
                    await self._complete(
                        principal,
                        run_id,
                        task_id,
                        video_step_id,
                        video_job_id=video_job_id,
                        child_task_id=child_task_id,
                        video=video,
                        child_result=child_result,
                        trace_id=trace_id,
                        attempts=attempts,
                    )
                    completed = True
                    return
                if child_status == "failed":
                    raw_code = str(child_result.get("error") or "video_failed")
                    if raw_code in _RETRYABLE_CHILD_CODES and attempts < _AUTO_RETRY_LIMIT:
                        attempts += 1
                        logger.warning(
                            "orchestration child failed; retrying once",
                            extra={
                                "run_id": str(run_id),
                                "video_job_id": str(video_job_id),
                                "error": raw_code,
                            },
                        )
                        await asyncio.sleep(0.1)
                        if cancel_event.is_set():
                            await self._cancel_run(
                                principal,
                                run_id,
                                task_id,
                                video_step_id,
                                video_job_id=video_job_id,
                                child_task_id=child_task_id,
                                attempts=attempts,
                                trace_id=trace_id,
                            )
                            return
                        video_job_id, child_task_id = await self._start_video_job(
                            principal,
                            run_id=run_id,
                            task_id=task_id,
                            video_step_id=video_step_id,
                            request=request,
                            data_context=data_context,
                            card_data=card_data,
                            trace_id=trace_id,
                            attempts=attempts,
                        )
                        last_progress = -1
                        last_write = 0.0
                        stage = "video_queued"
                        continue
                    message = str(
                        child_result.get("message") or video.get("error") or "Video task failed"
                    )
                    if attempts:
                        message = f"{message} (after {attempts} automatic retry)"
                    await self._fail(
                        principal,
                        run_id,
                        task_id,
                        video_step_id,
                        code=raw_code,
                        message=message,
                        video_job_id=video_job_id,
                        child_task_id=child_task_id,
                        trace_id=trace_id,
                        attempts=attempts,
                    )
                    completed = True
                    return

                progress = _map_progress(child_progress)
                stage_changed = new_stage != stage
                throttled = (
                    progress - last_progress >= _PROGRESS_MIN_DELTA
                    or now_mono - last_write >= _PROGRESS_MIN_SECONDS
                    or stage_changed
                )
                if throttled:
                    stage = str(new_stage)
                    last_progress = progress
                    last_write = now_mono
                    await self._set_run(
                        principal,
                        run_id,
                        {
                            "progress": progress,
                            "result": {
                                "stage": stage,
                                "progress": progress,
                                "videoJobId": str(video_job_id),
                                "videoAgentTaskId": str(child_task_id),
                            },
                        },
                        trace_id=trace_id,
                    )
                    await self._set_task(
                        principal,
                        task_id,
                        run_id,
                        progress=progress,
                        stage=stage,
                        video_job_id=video_job_id,
                        trace_id=trace_id,
                        attempts=attempts,
                    )
                    if video_step_id is not None:
                        await self._set_step(
                            principal,
                            video_step_id,
                            {"status": "running", "progress": child_progress},
                            trace_id=trace_id,
                        )

                if now_mono >= deadline:
                    await self._fail(
                        principal,
                        run_id,
                        task_id,
                        video_step_id,
                        code="orchestration_timeout",
                        message="Orchestration timed out waiting for the video task",
                        video_job_id=video_job_id,
                        child_task_id=child_task_id,
                        trace_id=trace_id,
                        attempts=attempts,
                    )
                    completed = True
                    return
        except asyncio.CancelledError:
            if not completed:
                await self._fail(
                    principal,
                    run_id,
                    task_id,
                    video_step_id,
                    code="cancelled",
                    message="Orchestration cancelled",
                    video_job_id=video_job_id,
                    child_task_id=child_task_id,
                    trace_id=trace_id,
                    attempts=attempts,
                    stage="cancelled",
                )
            raise
        except AppError as exc:
            if isinstance(exc, LeaseLost):
                # Fencing won: the run/task is terminal elsewhere. Stop the
                # local child instead of leaving ffmpeg running.
                await self._cancel_run(
                    principal,
                    run_id,
                    task_id,
                    video_step_id,
                    video_job_id=video_job_id,
                    child_task_id=child_task_id,
                    attempts=attempts,
                    trace_id=trace_id,
                )
            else:
                await self._fail(
                    principal,
                    run_id,
                    task_id,
                    video_step_id,
                    code=exc.code,
                    message=exc.message,
                    video_job_id=video_job_id,
                    child_task_id=child_task_id,
                    trace_id=trace_id,
                    attempts=attempts,
                )
        except Exception:
            logger.exception("orchestration run failed", extra={"run_id": str(run_id)})
            await self._fail(
                principal,
                run_id,
                task_id,
                video_step_id,
                code="internal_error",
                message="Orchestration failed",
                video_job_id=video_job_id,
                child_task_id=child_task_id,
                trace_id=trace_id,
                attempts=attempts,
            )
        finally:
            cancel_event.set()
            self._cancel_events.pop(run_id, None)

    async def _start_video_job(
        self,
        principal: Principal,
        *,
        run_id: UUID,
        task_id: UUID,
        video_step_id: UUID | None,
        request: VideoJobCreate,
        data_context: str,
        card_data: dict[str, Any] | None,
        trace_id: str | None,
        attempts: int,
    ) -> tuple[UUID, UUID]:
        created = await self.video_service.create_job(
            principal, request, trace_id, data_context=data_context, card_data=card_data
        )
        video_job_id = created.job_id
        child_task_id = created.task_id
        now = datetime.now(UTC)
        try:
            await self._set_run(
                principal,
                run_id,
                {
                    "video_task_id": video_job_id,
                    "progress": _PROGRESS_START,
                    "result": {
                        "stage": "video_queued",
                        "progress": _PROGRESS_START,
                        "videoJobId": str(video_job_id),
                        "videoAgentTaskId": str(child_task_id),
                        "attempts": attempts,
                    },
                },
                trace_id=trace_id,
            )
            if video_step_id is not None:
                await self._set_step(
                    principal,
                    video_step_id,
                    {
                        "status": "running",
                        "progress": 0,
                        "started_at": now,
                        "output": {
                            "videoJobId": str(video_job_id),
                            "videoAgentTaskId": str(child_task_id),
                            "attempts": attempts,
                        },
                    },
                    trace_id=trace_id,
                )
            await self._set_task(
                principal,
                task_id,
                run_id,
                progress=_PROGRESS_START,
                stage="video_queued",
                video_job_id=video_job_id,
                trace_id=trace_id,
                attempts=attempts,
            )
        except LeaseLost:
            # The run became terminal right after the child was created. Cancel
            # it here because the caller never receives the job id.
            try:
                await self.video_service.cancel(principal, video_job_id)
            except Exception:
                logger.warning(
                    "failed to cancel orphaned child video job",
                    extra={"run_id": str(run_id), "video_job_id": str(video_job_id)},
                    exc_info=True,
                )
            raise
        return video_job_id, child_task_id

    async def _cancel_run(
        self,
        principal: Principal,
        run_id: UUID,
        task_id: UUID,
        video_step_id: UUID | None,
        *,
        video_job_id: UUID | None,
        child_task_id: UUID | None,
        attempts: int,
        trace_id: str | None,
    ) -> None:
        if video_job_id is not None:
            try:
                await self.video_service.cancel(principal, video_job_id)
            except Exception:
                logger.warning(
                    "failed to cancel child video job",
                    extra={"run_id": str(run_id), "video_job_id": str(video_job_id)},
                    exc_info=True,
                )
        await self._fail(
            principal,
            run_id,
            task_id,
            video_step_id,
            code="cancelled",
            message=_CANCEL_MESSAGE,
            video_job_id=video_job_id,
            child_task_id=child_task_id,
            trace_id=trace_id,
            attempts=attempts,
            stage="cancelled",
        )

    async def _find_video_step(self, principal: Principal, run_id: UUID) -> UUID | None:
        page = await self.data_layer.list(
            "orchestration_step",
            principal.tenant_id,
            principal.user_id,
            PageParams(limit=10),
            FilterSet(equals={"run_id": run_id}),
        )
        for step in page.items:
            if step.get("name") == "video":
                return UUID(str(step["id"]))
        return None

    async def _read_child_task(self, principal: Principal, task_id: UUID | None) -> dict[str, Any]:
        if task_id is None:
            return {}
        try:
            return await self.data_layer.get(
                "agent_task", task_id, principal.tenant_id, principal.user_id
            )
        except Exception:
            return {}

    async def _complete(
        self,
        principal: Principal,
        run_id: UUID,
        task_id: UUID,
        video_step_id: UUID | None,
        *,
        video_job_id: UUID,
        child_task_id: UUID,
        video: dict[str, Any],
        child_result: dict[str, Any],
        trace_id: str | None,
        attempts: int,
    ) -> None:
        output_id = video.get("output_material_id")
        result = {
            "resultId": str(run_id),
            "videoJobId": str(video_job_id),
            "videoAgentTaskId": str(child_task_id),
            "outputMaterialId": str(output_id) if output_id else None,
            "model": child_result.get("model"),
            "durationSeconds": child_result.get("durationSeconds"),
            "width": child_result.get("width"),
            "height": child_result.get("height"),
            "hasAudio": child_result.get("hasAudio"),
            "progress": 100,
            "stage": "completed",
            "attempts": attempts,
        }
        await self._set_run(
            principal,
            run_id,
            {"status": "completed", "progress": 100, "error": None, "result": result},
            trace_id=trace_id,
            final=True,
        )
        await self.data_layer.update(
            "agent_task",
            task_id,
            principal.tenant_id,
            principal.user_id,
            {"status": "completed", "result": result},
            trace_id=trace_id,
            expected=self._lease_expected(),
        )
        if video_step_id is not None:
            await self._set_step(
                principal,
                video_step_id,
                {
                    "status": "completed",
                    "progress": 100,
                    "finished_at": datetime.now(UTC),
                    "output": {
                        "videoJobId": str(video_job_id),
                        "outputMaterialId": str(output_id) if output_id else None,
                    },
                },
                trace_id=trace_id,
            )

    async def _fail(
        self,
        principal: Principal,
        run_id: UUID,
        task_id: UUID,
        video_step_id: UUID | None,
        *,
        code: str,
        message: str,
        video_job_id: UUID | None,
        child_task_id: UUID | None,
        trace_id: str | None,
        attempts: int = 0,
        stage: str | None = None,
    ) -> None:
        result: dict[str, Any] = {
            "error": code,
            "message": message,
            "runId": str(run_id),
            "attempts": attempts,
        }
        if stage is not None:
            result["stage"] = stage
        if video_job_id is not None:
            result["videoTaskId"] = str(video_job_id)
            result["videoJobId"] = str(video_job_id)
        if child_task_id is not None:
            result["videoAgentTaskId"] = str(child_task_id)
        try:
            await self._set_run(
                principal,
                run_id,
                {"status": "failed", "error": message, "result": result},
                trace_id=trace_id,
                final=True,
            )
        except Exception:
            logger.warning("failed to mark orchestration run failed", exc_info=True)
        try:
            await self.data_layer.update(
                "agent_task",
                task_id,
                principal.tenant_id,
                principal.user_id,
                {"status": "failed", "result": result},
                trace_id=trace_id,
                expected=self._lease_expected(),
            )
        except Exception:
            logger.warning("failed to mark orchestration task failed", exc_info=True)
        if video_step_id is not None:
            try:
                await self._set_step(
                    principal,
                    video_step_id,
                    {
                        "status": "failed",
                        "error": message,
                        "finished_at": datetime.now(UTC),
                    },
                    trace_id=trace_id,
                )
            except Exception:
                logger.warning("failed to mark orchestration step failed", exc_info=True)

    def _lease_expected(self) -> dict[str, Any]:
        return {
            "owner_id": self.settings.instance_id,
            "status": ("queued", "running"),
        }

    async def _set_run(
        self,
        principal: Principal,
        run_id: UUID,
        data: dict[str, Any],
        *,
        trace_id: str | None,
        final: bool = False,
    ) -> None:
        await self.data_layer.update(
            "orchestration_run",
            run_id,
            principal.tenant_id,
            principal.user_id,
            data,
            trace_id=trace_id,
            audit=final,
            publish_event=final,
            expected=self._lease_expected(),
        )

    async def _set_step(
        self,
        principal: Principal,
        step_id: UUID,
        data: dict[str, Any],
        *,
        trace_id: str | None,
    ) -> None:
        await self.data_layer.update(
            "orchestration_step",
            step_id,
            principal.tenant_id,
            principal.user_id,
            data,
            trace_id=trace_id,
            audit=False,
            publish_event=False,
            expected=self._lease_expected(),
        )

    async def _set_task(
        self,
        principal: Principal,
        task_id: UUID,
        run_id: UUID,
        *,
        progress: int,
        stage: str,
        video_job_id: UUID | None = None,
        trace_id: str | None,
        attempts: int = 0,
    ) -> None:
        result: dict[str, Any] = {
            "runId": str(run_id),
            "progress": progress,
            "stage": stage,
            "attempts": attempts,
        }
        if video_job_id is not None:
            result["videoTaskId"] = str(video_job_id)
            result["videoJobId"] = str(video_job_id)
        await self.data_layer.update(
            "agent_task",
            task_id,
            principal.tenant_id,
            principal.user_id,
            {"result": result},
            trace_id=trace_id,
            audit=False,
            publish_event=False,
            expected=self._lease_expected(),
        )


def _map_progress(child_progress: int) -> int:
    bounded = max(0, min(100, child_progress))
    return min(_PROGRESS_MAX, _PROGRESS_START + round(bounded * _PROGRESS_SCALE))
