"""Video agent service: validation, job creation and history."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.agents.video.materials import filter_candidates
from app.agents.video.runner import CANCELLED_MESSAGE, VideoJobRunner
from app.agents.video.schemas import (
    CardPlanOut,
    ImageSelectionOut,
    StoryboardPlanOut,
    SubtitleTimingOut,
    TTSOptionsOut,
    TTSVoiceOut,
    VideoInputOut,
    VideoJobCreate,
    VideoJobCreated,
    VideoJobDetail,
    VideoJobOut,
    VideoJobPage,
)
from app.agents.video.tts import TTS_RATE_SET, TTS_RATES, TTS_VOICE_IDS, TTS_VOICES
from app.agents.video.types import ResolvedInputs, ResolvedMaterial
from app.common import metrics
from app.common.errors import (
    Conflict,
    NotFound,
    PayloadTooLarge,
    ServiceUnavailable,
    ValidationError,
)
from app.common.pagination import PageParams
from app.common.principal import Principal
from app.core.config import Settings
from app.data_layer.registry import FilterSet
from app.data_layer.service import DataLayerService

logger = logging.getLogger(__name__)

_JOB_STATUSES = frozenset({"queued", "running", "completed", "failed"})
_ACTIVE_JOB_STATUSES = frozenset({"queued", "running"})


class VideoService:
    def __init__(
        self,
        *,
        settings: Settings,
        data_layer: DataLayerService,
        runner: VideoJobRunner,
    ) -> None:
        self.settings = settings
        self.data_layer = data_layer
        self.runner = runner

    async def create_job(
        self,
        principal: Principal,
        request: VideoJobCreate,
        trace_id: str | None,
        *,
        data_context: str | None = None,
        card_data: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> VideoJobCreated:
        if idempotency_key:
            existing = await self._existing_job(principal, idempotency_key)
            if existing is not None:
                return existing
        if not self.settings.video_enabled:
            raise ServiceUnavailable("Video agent is disabled")
        model = self.runner.resolve_model(request.model)
        self.runner.require_llm()
        if not self.runner.renderer.available:
            raise ServiceUnavailable(
                "Video renderer is not available",
                details={"reason": "ffmpeg_missing"},
            )
        self.validate_options(request)
        self.validate_image_source(request, card_data=card_data)
        inputs = await self.resolve_inputs(principal, request)
        try:
            task, job = await self.runner.submit(
                principal,
                brief=request.brief,
                inputs=inputs,
                model=model,
                trace_id=trace_id,
                data_context=data_context,
                subtitles=request.subtitles,
                tts=request.tts,
                tts_voice=request.tts_voice,
                tts_rate=request.tts_rate,
                storyboard=request.storyboard,
                image_source=request.image_source,
                card_data=card_data,
                idempotency_key=idempotency_key,
            )
        except IntegrityError:
            existing = await self._existing_job(principal, idempotency_key)
            if existing is None:
                raise
            return existing
        task_id = UUID(str(task["id"]))
        job_id = UUID(str(job["id"]))
        return VideoJobCreated(
            job_id=job_id,
            task_id=task_id,
            status="queued",
            status_url=f"/api/v1/tasks/{task_id}",
            stream_url=f"/api/v1/stream/{task_id}",
            job_url=f"/api/v1/agents/video/jobs/{job_id}",
        )

    async def _existing_job(
        self, principal: Principal, idempotency_key: str | None
    ) -> VideoJobCreated | None:
        """Reuse the task/job created by an earlier request with the same key.

        Checked before creating and again after a duplicate-insert
        IntegrityError, so a lost Redis record never starts a second job.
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
        jobs = await self.data_layer.list(
            "video_task",
            principal.tenant_id,
            principal.user_id,
            PageParams(limit=1),
            FilterSet(equals={"agent_task_id": task_id}),
        )
        if not jobs.items:
            raise Conflict(
                "Idempotent video job is still being created",
                code="idempotency_in_progress",
                details={"retryable": True},
                headers={"Retry-After": "1"},
            )
        job = jobs.items[0]
        job_id = UUID(str(job["id"]))
        logger.warning(
            "idempotency record lost; reusing existing video job",
            extra={"task_id": str(task_id), "job_id": str(job_id)},
        )
        return VideoJobCreated(
            job_id=job_id,
            task_id=task_id,
            status=str(job.get("status") or "queued"),
            status_url=f"/api/v1/tasks/{task_id}",
            stream_url=f"/api/v1/stream/{task_id}",
            job_url=f"/api/v1/agents/video/jobs/{job_id}",
        )

    async def cancel(self, principal: Principal, job_id: UUID) -> VideoJobOut:
        row = await self.data_layer.get(
            "video_task", job_id, principal.tenant_id, principal.user_id
        )
        if row.get("status") not in _ACTIVE_JOB_STATUSES:
            metrics.TASK_CANCEL_REQUESTS.labels(type="video", result="conflict").inc()
            raise Conflict("Only active video jobs can be cancelled")

        started = time.monotonic()
        try:
            local = await self.runner.cancel(principal, job_id)
        except Exception:
            metrics.TASK_CANCEL_REQUESTS.labels(type="video", result="unavailable").inc()
            raise
        metrics.TASK_CANCEL_REQUESTS.labels(
            type="video", result="local" if local else "signaled"
        ).inc()

        deadline = time.monotonic() + self.settings.cancellation_wait_seconds
        while row.get("status") in _ACTIVE_JOB_STATUSES:
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.1)
            row = await self.data_layer.get(
                "video_task", job_id, principal.tenant_id, principal.user_id
            )
        metrics.TASK_CANCEL_WAIT.labels(type="video").observe(time.monotonic() - started)
        if row.get("status") in _ACTIVE_JOB_STATUSES:
            outcome = "timeout"
        elif row.get("error") == CANCELLED_MESSAGE:
            outcome = "confirmed"
        else:
            outcome = "finished_other"
        metrics.TASK_CANCEL_OUTCOMES.labels(type="video", outcome=outcome).inc()
        return self._to_out(row)

    async def resolve_inputs(self, principal: Principal, request: VideoJobCreate) -> ResolvedInputs:
        image_ids = list(request.image_material_ids)
        if len(image_ids) > self.settings.video_max_images:
            raise ValidationError(
                "Too many images",
                details={"maxImages": self.settings.video_max_images, "count": len(image_ids)},
            )
        if len(set(image_ids)) != len(image_ids):
            raise ValidationError("Duplicate image material ids")
        if request.audio_material_id is not None and request.audio_material_id in image_ids:
            raise ValidationError("Audio material cannot also be an image")
        if request.image_source == "generate":
            if image_ids:
                raise ValidationError(
                    "Generated cards cannot be combined with image materials",
                    details={"reason": "image_source_conflict"},
                )
        elif not image_ids:
            await self._ensure_images_available(principal)

        images: list[ResolvedMaterial] = []
        for material_id in image_ids:
            row = await self.data_layer.get(
                "material", material_id, principal.tenant_id, principal.user_id
            )
            self._check_type(row, expected="image", material_id=material_id)
            self._check_size(row, expected="image", material_id=material_id)
            images.append(_resolved(row))

        audio: ResolvedMaterial | None = None
        if request.audio_material_id is not None:
            row = await self.data_layer.get(
                "material",
                request.audio_material_id,
                principal.tenant_id,
                principal.user_id,
            )
            self._check_type(row, expected="audio", material_id=request.audio_material_id)
            self._check_size(row, expected="audio", material_id=request.audio_material_id)
            audio = _resolved(row)

        return ResolvedInputs(images=tuple(images), audio=audio)

    async def _ensure_images_available(self, principal: Principal) -> None:
        if not self.settings.video_auto_material_enabled:
            raise ValidationError(
                "At least one image material is required",
                details={"reason": "no_images"},
            )
        result = await self.data_layer.list(
            "material",
            principal.tenant_id,
            principal.user_id,
            PageParams(limit=self.settings.video_auto_material_candidates),
            FilterSet(equals={"type": "image"}),
        )
        candidates = filter_candidates(
            result.items,
            excluded_ids=(),
            max_bytes=self.settings.upload_limit_for("image"),
            limit=1,
        )
        if not candidates:
            raise ValidationError(
                "No usable image in the material library",
                details={"reason": "no_image_materials"},
            )

    def validate_options(self, request: VideoJobCreate) -> None:
        if not request.tts:
            if request.tts_voice or request.tts_rate:
                raise ValidationError(
                    "ttsVoice/ttsRate require tts=true",
                    details={"reason": "tts_options_require_tts"},
                )
            return
        if request.audio_material_id is not None:
            raise ValidationError(
                "tts and audioMaterialId cannot be used together",
                details={"reason": "tts_audio_conflict"},
            )
        allowed_voices = TTS_VOICE_IDS | {self.settings.video_tts_voice}
        if request.tts_voice is not None and request.tts_voice not in allowed_voices:
            raise ValidationError(
                "Unsupported TTS voice",
                details={"reason": "tts_voice_not_supported"},
            )
        allowed_rates = TTS_RATE_SET | {self.settings.video_tts_rate}
        if request.tts_rate is not None and request.tts_rate not in allowed_rates:
            raise ValidationError(
                "Unsupported TTS rate",
                details={"reason": "tts_rate_not_supported"},
            )
        provider = self.runner.tts_provider
        if provider is None or not provider.available:
            raise ServiceUnavailable(
                "TTS provider is not available",
                details={"reason": "tts_unavailable"},
            )

    def tts_options(self) -> TTSOptionsOut:
        return TTSOptionsOut(
            voices=[
                TTSVoiceOut(
                    id=voice.id,
                    label=voice.label,
                    locale=voice.locale,
                    gender=voice.gender,
                )
                for voice in TTS_VOICES
            ],
            rates=list(TTS_RATES),
            default_voice=self.settings.video_tts_voice,
            default_rate=self.settings.video_tts_rate,
        )

    def validate_image_source(
        self,
        request: VideoJobCreate,
        *,
        card_data: dict[str, Any] | None,
    ) -> None:
        if request.image_source != "generate":
            return
        if request.image_material_ids:
            raise ValidationError(
                "Generated cards cannot be combined with image materials",
                details={"reason": "image_source_conflict"},
            )
        if not card_data:
            raise ValidationError(
                "Generated cards require customer data (use orchestration)",
                details={"reason": "card_data_required"},
            )

    async def list_jobs(
        self,
        principal: Principal,
        page: PageParams,
        *,
        status: str | None = None,
        q: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
    ) -> VideoJobPage:
        equals: dict[str, Any] = {}
        if status is not None:
            if status not in _JOB_STATUSES:
                raise ValidationError(
                    "Unknown video job status",
                    details={"status": status, "allowed": sorted(_JOB_STATUSES)},
                )
            equals["status"] = status
        ranges: dict[str, tuple[datetime | None, datetime | None]] = {}
        if created_from or created_to:
            ranges["created_at"] = (created_from, created_to)
        result = await self.data_layer.list(
            "video_task",
            principal.tenant_id,
            principal.user_id,
            page,
            FilterSet(equals=equals, ranges=ranges, q=q),
        )
        return VideoJobPage(
            items=[self._to_out(item) for item in result.items],
            next_cursor=result.next_cursor,
            has_more=result.has_more,
        )

    async def get_job(self, principal: Principal, job_id: UUID) -> VideoJobOut:
        row = await self.data_layer.get(
            "video_task", job_id, principal.tenant_id, principal.user_id
        )
        return self._to_out(row)

    async def get_job_detail(self, principal: Principal, job_id: UUID) -> VideoJobDetail:
        row = await self.data_layer.get(
            "video_task", job_id, principal.tenant_id, principal.user_id
        )
        base = self._to_out(row)
        inputs: list[VideoInputOut] = []
        for material_id, role in [
            *[(item, "image") for item in base.image_material_ids],
            *([(base.audio_material_id, "audio")] if base.audio_material_id else []),
        ]:
            try:
                material = await self.data_layer.get(
                    "material", material_id, principal.tenant_id, principal.user_id
                )
            except NotFound:
                continue
            inputs.append(
                VideoInputOut(
                    id=UUID(str(material["id"])),
                    type=str(material["type"]),
                    role=role,
                    filename=material.get("filename"),
                    mime_type=material.get("mime_type"),
                    size_bytes=material.get("size_bytes"),
                    download_url=f"/api/v1/files/{material['id']}",
                )
            )
        subtitle_timing = _parse_jsonb(SubtitleTimingOut, row.get("subtitle_timing"), job_id=job_id)
        storyboard_plan = _parse_jsonb(StoryboardPlanOut, row.get("storyboard_plan"), job_id=job_id)
        image_selection = _parse_jsonb(ImageSelectionOut, row.get("image_selection"), job_id=job_id)
        card_plan = _parse_jsonb(CardPlanOut, row.get("card_plan"), job_id=job_id)
        return VideoJobDetail(
            **base.model_dump(),
            subtitle_timing=subtitle_timing,
            storyboard_plan=storyboard_plan,
            image_selection=image_selection,
            card_plan=card_plan,
            inputs=inputs,
        )

    def _to_out(self, row: dict[str, Any]) -> VideoJobOut:
        image_ids = [UUID(str(item)) for item in row.get("input_material_ids") or []]
        audio_id = _optional_uuid(row.get("audio_material_id"))
        output_id = _optional_uuid(row.get("output_material_id"))
        return VideoJobOut(
            id=UUID(str(row["id"])),
            task_id=UUID(str(row["agent_task_id"])),
            status=str(row["status"]),
            brief=str(row["brief"]),
            image_source=_image_source(row.get("image_source")),
            script=row.get("script"),
            image_material_ids=image_ids,
            audio_material_id=audio_id,
            output_material_id=output_id,
            subtitles=bool(row.get("subtitles")),
            tts=bool(row.get("tts")),
            tts_voice=str(row["tts_voice"]) if row.get("tts_voice") else None,
            tts_rate=str(row["tts_rate"]) if row.get("tts_rate") else None,
            storyboard=bool(row.get("storyboard")),
            progress=int(row.get("progress") or 0),
            error=row.get("error"),
            download_url=f"/api/v1/files/{output_id}" if output_id else None,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _check_type(self, row: dict[str, Any], *, expected: str, material_id: UUID) -> None:
        if row.get("type") != expected:
            raise ValidationError(
                "Unexpected material type",
                details={
                    "materialId": str(material_id),
                    "expectedType": expected,
                    "actualType": row.get("type"),
                },
            )
        mime = str(row.get("mime_type") or "").lower()
        allowed = (
            {"image/png", "image/jpeg", "image/webp"}
            if expected == "image"
            else {
                "audio/mpeg",
                "audio/wav",
                "audio/x-wav",
                "audio/wave",
                "audio/mp4",
                "audio/x-m4a",
                "audio/ogg",
                "audio/flac",
                "audio/aac",
            }
        )
        if mime not in allowed:
            raise ValidationError(
                "Unsupported material MIME type",
                details={"materialId": str(material_id), "mimeType": mime},
            )

    def _check_size(self, row: dict[str, Any], *, expected: str, material_id: UUID) -> None:
        limit = self.settings.upload_limit_for(expected)
        size = int(row.get("size_bytes") or 0)
        if size > limit:
            raise PayloadTooLarge(
                "Material is too large",
                details={"materialId": str(material_id), "maxBytes": limit, "actualBytes": size},
            )


def _resolved(row: dict[str, Any]) -> ResolvedMaterial:
    return ResolvedMaterial(
        id=UUID(str(row["id"])),
        type=str(row["type"]),
        storage_key=str(row["storage_key"]),
        mime_type=row.get("mime_type"),
        filename=row.get("filename"),
        size_bytes=row.get("size_bytes"),
    )


def _optional_uuid(value: Any) -> UUID | None:
    return UUID(str(value)) if value else None


def _image_source(value: Any) -> Literal["library", "generate"]:
    return "generate" if value == "generate" else "library"


def _parse_jsonb(model_cls: type[Any], value: Any, *, job_id: UUID) -> Any | None:
    if not isinstance(value, dict):
        return None
    try:
        return model_cls.model_validate(value)
    except (ValueError, TypeError):
        logger.warning(
            "invalid video job jsonb",
            exc_info=True,
            extra={"job_id": str(job_id)},
        )
        return None
