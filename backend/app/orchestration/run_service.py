"""Orchestration service: validation, run creation, history and detail."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.agents.video.schemas import CardPlanOut, ImageSelectionOut, VideoJobCreate
from app.agents.video.service import VideoService
from app.common.errors import Conflict, LeaseLost, NotFound, ServiceUnavailable, ValidationError
from app.common.lease import lease_fields
from app.common.pagination import PageParams
from app.common.principal import Principal
from app.core.config import Settings
from app.data_layer.registry import FilterSet
from app.data_layer.service import DataLayerService
from app.orchestration.context import MAX_TOTAL_VISITS, fetch_sources
from app.orchestration.run_schemas import (
    OrchestrationRunCreate,
    OrchestrationRunCreated,
    OrchestrationRunDetail,
    OrchestrationRunOut,
    OrchestrationRunPage,
    OrchestrationStepOut,
    SourceCustomerOut,
    SourceSnapshotOut,
    SourceVisitOut,
)

if TYPE_CHECKING:
    from app.orchestration.run_runner import OrchestrationRunner

_RUN_STATUSES = frozenset({"queued", "running", "completed", "failed"})
_ACTIVE_STATUSES = frozenset({"queued", "running"})
_DEFAULT_STAGE = "collecting"
_CANCEL_TIMEOUT_SECONDS = 10.0
_CANCEL_MESSAGE = "Orchestration cancelled by user"

logger = logging.getLogger(__name__)


class OrchestrationService:
    def __init__(
        self,
        *,
        settings: Settings,
        data_layer: DataLayerService,
        video_service: VideoService,
        runner: OrchestrationRunner,
    ) -> None:
        self.settings = settings
        self.data_layer = data_layer
        self.video_service = video_service
        self.runner = runner

    async def create_run(
        self,
        principal: Principal,
        request: OrchestrationRunCreate,
        trace_id: str | None,
        *,
        idempotency_key: str | None = None,
    ) -> OrchestrationRunCreated:
        if idempotency_key:
            existing = await self._existing_run(principal, idempotency_key)
            if existing is not None:
                return existing
        _validate_selection(request)
        if not self.settings.video_enabled:
            raise ServiceUnavailable("Video agent is disabled")
        video_request = VideoJobCreate(
            brief=request.brief,
            image_source=request.image_source,
            image_material_ids=request.image_material_ids,
            audio_material_id=request.audio_material_id,
            model=request.model,
            subtitles=request.subtitles,
            tts=request.tts,
            tts_voice=request.tts_voice,
            tts_rate=request.tts_rate,
            storyboard=request.storyboard,
        )
        model = self.video_service.runner.resolve_model(request.model)
        self.video_service.runner.require_llm()
        if not self.video_service.runner.renderer.available:
            raise ServiceUnavailable(
                "Video renderer is not available",
                details={"reason": "ffmpeg_missing"},
            )
        self.video_service.validate_options(video_request)
        await self.video_service.resolve_inputs(principal, video_request)
        snapshot, context = await fetch_sources(
            self.data_layer,
            principal,
            request.customer_card_ids,
            request.visit_record_ids,
            request.visit_limit_per_customer,
            max_context_chars=self.settings.orchestration_context_max_chars,
        )

        input_payload = {
            "kind": request.kind,
            "brief": request.brief,
            "customerCardIds": [str(item) for item in request.customer_card_ids],
            "visitRecordIds": (
                None
                if request.visit_record_ids is None
                else [str(item) for item in request.visit_record_ids]
            ),
            "visitLimitPerCustomer": request.visit_limit_per_customer,
            "imageSource": request.image_source,
            "imageMaterialIds": [str(item) for item in request.image_material_ids],
            "audioMaterialId": (
                str(request.audio_material_id) if request.audio_material_id else None
            ),
            "model": model.alias,
            "subtitles": request.subtitles,
            "tts": request.tts,
            "storyboard": request.storyboard,
        }
        task: dict[str, Any] | None = None
        run: dict[str, Any] | None = None
        try:
            lease = lease_fields(
                owner_id=self.settings.instance_id,
                ttl_seconds=self.settings.task_lease_ttl_seconds,
                now=datetime.now(UTC),
            )
            task = await self.data_layer.create(
                "agent_task",
                principal.tenant_id,
                principal.user_id,
                {
                    "type": "orchestration",
                    "input": input_payload,
                    "status": "queued",
                    "trace_id": trace_id,
                    "idempotency_key": idempotency_key,
                    **lease,
                },
                trace_id=trace_id,
                allow_system_fields=True,
            )
            task_id = UUID(str(task["id"]))
            run = await self.data_layer.create(
                "orchestration_run",
                principal.tenant_id,
                principal.user_id,
                {
                    "agent_task_id": task_id,
                    "kind": request.kind,
                    "status": "queued",
                    "brief": request.brief,
                    "input": input_payload,
                    "source_snapshot": snapshot,
                    "progress": 10,
                    "result": {"progress": 10, "stage": _DEFAULT_STAGE},
                    **lease,
                },
                trace_id=trace_id,
                allow_system_fields=True,
            )
            run_id = UUID(str(run["id"]))
            await self.data_layer.update(
                "agent_task",
                task_id,
                principal.tenant_id,
                principal.user_id,
                {"result": {"runId": str(run_id), "progress": 10, "stage": _DEFAULT_STAGE}},
                audit=False,
                publish_event=False,
                expected={
                    "owner_id": self.settings.instance_id,
                    "status": ("queued", "running"),
                },
            )
            await self._create_steps(
                principal, run_id, len(request.customer_card_ids), len(snapshot["visits"]), trace_id
            )
        except IntegrityError:
            await self._cleanup_failed_creation(principal, task, run, trace_id)
            existing = await self._existing_run(principal, idempotency_key)
            if existing is None:
                raise
            return existing
        except Exception:
            await self._cleanup_failed_creation(principal, task, run, trace_id)
            raise

        self.runner.submit(
            principal,
            run_id=run_id,
            task_id=task_id,
            request=video_request,
            data_context=context,
            card_data=snapshot if request.image_source == "generate" else None,
            trace_id=trace_id,
        )
        return OrchestrationRunCreated(
            run_id=run_id,
            task_id=task_id,
            status="queued",
            status_url=f"/api/v1/tasks/{task_id}",
            stream_url=f"/api/v1/stream/{task_id}",
            run_url=f"/api/v1/agents/orchestration/runs/{run_id}",
        )

    async def _existing_run(
        self, principal: Principal, idempotency_key: str | None
    ) -> OrchestrationRunCreated | None:
        """Reuse the run created by an earlier request with the same key.

        Checked before creating and again after a duplicate-insert
        IntegrityError, so a lost Redis record never starts a second run.
        """
        if not idempotency_key:
            return None
        tasks = await self.data_layer.list(
            "agent_task",
            principal.tenant_id,
            principal.user_id,
            PageParams(limit=1),
            FilterSet(equals={"idempotency_key": idempotency_key}),
        )
        if not tasks.items:
            return None
        task_id = UUID(str(tasks.items[0]["id"]))
        runs = await self.data_layer.list(
            "orchestration_run",
            principal.tenant_id,
            principal.user_id,
            PageParams(limit=1),
            FilterSet(equals={"agent_task_id": task_id}),
        )
        if not runs.items:
            raise Conflict(
                "Idempotent orchestration run is still being created",
                code="idempotency_in_progress",
                details={"retryable": True},
                headers={"Retry-After": "1"},
            )
        run = runs.items[0]
        run_id = UUID(str(run["id"]))
        logger.warning(
            "idempotency record lost; reusing existing orchestration run",
            extra={"task_id": str(task_id), "run_id": str(run_id)},
        )
        return OrchestrationRunCreated(
            run_id=run_id,
            task_id=task_id,
            status=str(run.get("status") or "queued"),
            status_url=f"/api/v1/tasks/{task_id}",
            stream_url=f"/api/v1/stream/{task_id}",
            run_url=f"/api/v1/agents/orchestration/runs/{run_id}",
        )

    async def cancel_run(
        self,
        principal: Principal,
        run_id: UUID,
        trace_id: str | None,
    ) -> OrchestrationRunOut:
        row = await self.data_layer.get(
            "orchestration_run", run_id, principal.tenant_id, principal.user_id
        )
        if row.get("status") not in _ACTIVE_STATUSES:
            raise Conflict("Only active runs can be cancelled")

        event = self.runner.request_cancel(run_id)
        if event is not None:
            try:
                await asyncio.wait_for(event.wait(), timeout=_CANCEL_TIMEOUT_SECONDS)
            except TimeoutError:
                pass

        row = await self.data_layer.get(
            "orchestration_run", run_id, principal.tenant_id, principal.user_id
        )
        if row.get("status") == "completed":
            raise Conflict("Run completed before it could be cancelled")
        if row.get("status") in _ACTIVE_STATUSES:
            await self._mark_cancelled(principal, row, trace_id)
            row = await self.data_layer.get(
                "orchestration_run", run_id, principal.tenant_id, principal.user_id
            )
        return self._to_out(row)

    async def retry_run(
        self,
        principal: Principal,
        run_id: UUID,
        trace_id: str | None,
    ) -> OrchestrationRunCreated:
        row = await self.data_layer.get(
            "orchestration_run", run_id, principal.tenant_id, principal.user_id
        )
        if row.get("status") != "failed":
            raise Conflict("Only failed runs can be retried")
        request = _request_from_input(row.get("input"))
        return await self.create_run(principal, request, trace_id)

    async def _mark_cancelled(
        self,
        principal: Principal,
        row: dict[str, Any],
        trace_id: str | None,
    ) -> None:
        run_id = UUID(str(row["id"]))
        task_id = UUID(str(row["agent_task_id"]))
        raw_result = row.get("result")
        result: dict[str, Any] = raw_result if isinstance(raw_result, dict) else {}
        attempts = int(result.get("attempts") or 0)
        result.update(
            {
                "stage": "cancelled",
                "error": "cancelled",
                "message": _CANCEL_MESSAGE,
                "attempts": attempts,
            }
        )
        video_job_id = row.get("video_task_id")
        if video_job_id:
            result["videoJobId"] = str(video_job_id)
            result["videoTaskId"] = str(video_job_id)
            try:
                await self.video_service.cancel(principal, UUID(str(video_job_id)))
            except Exception:
                pass
        await self.data_layer.update(
            "orchestration_run",
            run_id,
            principal.tenant_id,
            principal.user_id,
            {
                "status": "failed",
                "error": _CANCEL_MESSAGE,
                "result": result,
            },
            trace_id=trace_id,
        )
        await self.data_layer.update(
            "agent_task",
            task_id,
            principal.tenant_id,
            principal.user_id,
            {"status": "failed", "result": result},
            trace_id=trace_id,
        )
        steps = await self.data_layer.list(
            "orchestration_step",
            principal.tenant_id,
            principal.user_id,
            PageParams(limit=10),
            FilterSet(equals={"run_id": run_id}),
        )
        for step in steps.items:
            if step.get("status") not in _ACTIVE_STATUSES:
                continue
            try:
                await self.data_layer.update(
                    "orchestration_step",
                    UUID(str(step["id"])),
                    principal.tenant_id,
                    principal.user_id,
                    {
                        "status": "failed",
                        "error": _CANCEL_MESSAGE,
                        "finished_at": datetime.now(UTC),
                    },
                    audit=False,
                    publish_event=False,
                    trace_id=trace_id,
                    expected={"status": _ACTIVE_STATUSES},
                )
            except LeaseLost:
                # The step finished between the read and the write; the run/task
                # terminal state recorded above still reflects the cancel.
                continue

    async def _create_steps(
        self,
        principal: Principal,
        run_id: UUID,
        customer_count: int,
        visit_count: int,
        trace_id: str | None,
    ) -> None:
        now = datetime.now(UTC)
        owner_id = self.settings.instance_id
        await self.data_layer.create(
            "orchestration_step",
            principal.tenant_id,
            principal.user_id,
            {
                "run_id": run_id,
                "seq": 0,
                "name": "collect",
                "status": "completed",
                "progress": 100,
                "output": {"customerCount": customer_count, "visitCount": visit_count},
                "started_at": now,
                "finished_at": now,
                "owner_id": owner_id,
            },
            trace_id=trace_id,
            allow_system_fields=True,
        )
        await self.data_layer.create(
            "orchestration_step",
            principal.tenant_id,
            principal.user_id,
            {
                "run_id": run_id,
                "seq": 1,
                "name": "video",
                "status": "queued",
                "progress": 0,
                "output": {},
                "owner_id": owner_id,
            },
            trace_id=trace_id,
            allow_system_fields=True,
        )

    async def _cleanup_failed_creation(
        self,
        principal: Principal,
        task: dict[str, Any] | None,
        run: dict[str, Any] | None,
        trace_id: str | None,
    ) -> None:
        if run is not None:
            run_id = UUID(str(run["id"]))
            try:
                await self.data_layer.update(
                    "orchestration_run",
                    run_id,
                    principal.tenant_id,
                    principal.user_id,
                    {
                        "status": "failed",
                        "error": "internal_error",
                        "result": {"error": "internal_error", "message": "Unable to create run"},
                    },
                    audit=False,
                    publish_event=False,
                    trace_id=trace_id,
                )
            except Exception:
                pass
            try:
                steps = await self.data_layer.list(
                    "orchestration_step",
                    principal.tenant_id,
                    principal.user_id,
                    PageParams(limit=10),
                    FilterSet(equals={"run_id": run_id}),
                )
                for step in steps.items:
                    if step.get("status") in {"queued", "running"}:
                        await self.data_layer.update(
                            "orchestration_step",
                            UUID(str(step["id"])),
                            principal.tenant_id,
                            principal.user_id,
                            {
                                "status": "failed",
                                "error": "internal_error",
                                "finished_at": datetime.now(UTC),
                            },
                            audit=False,
                            publish_event=False,
                            trace_id=trace_id,
                            expected={"status": _ACTIVE_STATUSES},
                        )
            except Exception:
                pass
        if task is not None:
            try:
                await self.data_layer.update(
                    "agent_task",
                    UUID(str(task["id"])),
                    principal.tenant_id,
                    principal.user_id,
                    {
                        "status": "failed",
                        "result": {"error": "internal_error", "message": "Unable to create run"},
                    },
                    audit=False,
                    publish_event=False,
                    trace_id=trace_id,
                )
            except Exception:
                pass

    async def list_runs(
        self,
        principal: Principal,
        page: PageParams,
        *,
        status: str | None = None,
        q: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
    ) -> OrchestrationRunPage:
        equals: dict[str, Any] = {}
        if status is not None:
            if status not in _RUN_STATUSES:
                raise ValidationError(
                    "Unknown orchestration status",
                    details={"status": status, "allowed": sorted(_RUN_STATUSES)},
                )
            equals["status"] = status
        ranges: dict[str, tuple[datetime | None, datetime | None]] = {}
        if created_from or created_to:
            ranges["created_at"] = (created_from, created_to)
        result = await self.data_layer.list(
            "orchestration_run",
            principal.tenant_id,
            principal.user_id,
            page,
            FilterSet(equals=equals, ranges=ranges, q=q),
        )
        return OrchestrationRunPage(
            items=[self._to_out(item) for item in result.items],
            next_cursor=result.next_cursor,
            has_more=result.has_more,
        )

    async def get_run(self, principal: Principal, run_id: UUID) -> OrchestrationRunOut:
        row = await self.data_layer.get(
            "orchestration_run", run_id, principal.tenant_id, principal.user_id
        )
        return self._to_out(row)

    async def get_run_detail(self, principal: Principal, run_id: UUID) -> OrchestrationRunDetail:
        row = await self.data_layer.get(
            "orchestration_run", run_id, principal.tenant_id, principal.user_id
        )
        base = self._to_out(row)
        step_page = await self.data_layer.list(
            "orchestration_step",
            principal.tenant_id,
            principal.user_id,
            PageParams(limit=10),
            FilterSet(equals={"run_id": run_id}),
        )
        steps = [
            OrchestrationStepOut(
                seq=int(item["seq"]),
                name=str(item["name"]),
                status=str(item["status"]),
                progress=int(item.get("progress") or 0),
                error=item.get("error"),
                started_at=item.get("started_at"),
                finished_at=item.get("finished_at"),
            )
            for item in sorted(step_page.items, key=lambda step: int(step["seq"]))
        ]
        snapshot = _snapshot_out(row.get("source_snapshot"))
        raw_input = row.get("input")
        input_payload: dict[str, Any] = raw_input if isinstance(raw_input, dict) else {}
        image_ids = [UUID(str(item)) for item in input_payload.get("imageMaterialIds") or []]
        image_source: Literal["library", "generate"] = (
            "generate" if input_payload.get("imageSource") == "generate" else "library"
        )
        image_selection: ImageSelectionOut | None = None
        card_plan: CardPlanOut | None = None
        if base.video_job_id is not None:
            try:
                video_row = await self.data_layer.get(
                    "video_task",
                    base.video_job_id,
                    principal.tenant_id,
                    principal.user_id,
                )
            except NotFound:
                video_row = None
            if video_row is not None:
                image_ids = [UUID(str(item)) for item in video_row.get("input_material_ids") or []]
                image_source = (
                    "generate" if video_row.get("image_source") == "generate" else "library"
                )
                raw_selection = video_row.get("image_selection")
                if isinstance(raw_selection, dict):
                    try:
                        image_selection = ImageSelectionOut.model_validate(raw_selection)
                    except (ValueError, TypeError):
                        image_selection = None
                raw_cards = video_row.get("card_plan")
                if isinstance(raw_cards, dict):
                    try:
                        card_plan = CardPlanOut.model_validate(raw_cards)
                    except (ValueError, TypeError):
                        card_plan = None
        audio_id = input_payload.get("audioMaterialId")
        return OrchestrationRunDetail(
            **base.model_dump(),
            steps=steps,
            sources=snapshot,
            image_source=image_source,
            image_material_ids=image_ids,
            image_selection=image_selection,
            card_plan=card_plan,
            audio_material_id=UUID(str(audio_id)) if audio_id else None,
        )

    def _to_out(self, row: dict[str, Any]) -> OrchestrationRunOut:
        raw_result = row.get("result")
        result: dict[str, Any] = raw_result if isinstance(raw_result, dict) else {}
        video_job_id = UUID(str(row["video_task_id"])) if row.get("video_task_id") else None
        video_agent_task_id = result.get("videoAgentTaskId")
        output_id = result.get("outputMaterialId")
        return OrchestrationRunOut(
            id=UUID(str(row["id"])),
            task_id=UUID(str(row["agent_task_id"])),
            kind=str(row["kind"]),
            status=str(row["status"]),
            brief=str(row["brief"]),
            progress=int(row.get("progress") or 0),
            stage=result.get("stage"),
            error=row.get("error"),
            video_job_id=video_job_id,
            video_agent_task_id=(UUID(str(video_agent_task_id)) if video_agent_task_id else None),
            output_material_id=UUID(str(output_id)) if output_id else None,
            download_url=f"/api/v1/files/{output_id}" if output_id else None,
            attempts=int(result.get("attempts") or 0),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


def _request_from_input(value: Any) -> OrchestrationRunCreate:
    if not isinstance(value, dict):
        raise ValidationError("Run input is incomplete")
    try:
        return OrchestrationRunCreate(
            kind=value["kind"],
            brief=value["brief"],
            customer_card_ids=value["customerCardIds"],
            visit_record_ids=value.get("visitRecordIds"),
            visit_limit_per_customer=value.get("visitLimitPerCustomer", 5),
            image_source=value.get("imageSource", "library"),
            image_material_ids=value.get("imageMaterialIds", []),
            audio_material_id=value.get("audioMaterialId"),
            model=value.get("model"),
            subtitles=bool(value.get("subtitles", False)),
            tts=bool(value.get("tts", False)),
            storyboard=bool(value.get("storyboard", False)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError("Run input is incomplete") from exc


def _validate_selection(request: OrchestrationRunCreate) -> None:
    if request.image_source == "generate" and request.image_material_ids:
        raise ValidationError(
            "Generated cards cannot be combined with image materials",
            details={"reason": "image_source_conflict"},
        )
    if len(set(request.customer_card_ids)) != len(request.customer_card_ids):
        raise ValidationError("Duplicate customer card ids")
    if request.visit_record_ids is not None:
        if len(request.visit_record_ids) > MAX_TOTAL_VISITS:
            raise ValidationError(
                "Too many visit records",
                details={"max": MAX_TOTAL_VISITS, "count": len(request.visit_record_ids)},
            )
        if len(set(request.visit_record_ids)) != len(request.visit_record_ids):
            raise ValidationError("Duplicate visit record ids")


def _snapshot_out(value: Any) -> SourceSnapshotOut:
    if not isinstance(value, dict):
        return SourceSnapshotOut()
    try:
        return SourceSnapshotOut(
            customers=[
                SourceCustomerOut(
                    id=UUID(str(item["id"])),
                    name=str(item.get("name") or ""),
                    company=item.get("company"),
                    title=item.get("title"),
                    tags=[str(tag) for tag in item.get("tags") or [] if str(tag).strip()][:6],
                    visit_count=int(item.get("visitCount") or 0),
                )
                for item in value.get("customers") or []
                if isinstance(item, dict) and item.get("id")
            ],
            visits=[
                SourceVisitOut(
                    id=UUID(str(item["id"])),
                    customer_id=UUID(str(item["customerId"])),
                    visited_at=str(item.get("visitedAt") or ""),
                    result=item.get("result"),
                    excerpt=str(item.get("excerpt") or ""),
                )
                for item in value.get("visits") or []
                if isinstance(item, dict) and item.get("id") and item.get("customerId")
            ],
            truncated=bool(value.get("truncated")),
        )
    except (KeyError, TypeError, ValueError):
        return SourceSnapshotOut()
