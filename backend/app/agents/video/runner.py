"""Async video job runner: script generation + ffmpeg rendering."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import shutil
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from redis.asyncio import Redis

from app.agents.generation import (
    GenerationSlot,
    SlotLeaseHeartbeat,
    acquire_generation_slot,
    video_slot_key,
)
from app.agents.video.cards import (
    CardPlan,
    build_card_plan,
    build_card_plan_payload,
    write_cards,
)
from app.agents.video.materials import (
    MaterialCandidate,
    MaterialSelection,
    SelectionSource,
    build_image_selection,
    build_material_messages,
    fallback_indexes,
    filter_candidates,
    initial_image_selection,
    parse_material_selection,
)
from app.agents.video.prompts import build_script_messages
from app.agents.video.renderer import (
    ProgressCallback,
    RenderSpec,
    VideoRenderer,
    VideoRenderError,
    even_dimensions,
    plan_image_durations,
)
from app.agents.video.storyboard import (
    ShotRange,
    StoryboardPlan,
    build_fallback_plan,
    build_llm_plan,
    build_storyboard_messages,
    flatten_image_durations,
    parse_storyboard,
)
from app.agents.video.subtitles import (
    Timing,
    build_timing,
    clean_script,
    split_sentences,
    write_ass,
)
from app.agents.video.tts import TTSError, TTSProvider
from app.agents.video.types import ResolvedInputs, ResolvedMaterial, SpeechBoundary
from app.common import metrics
from app.common.cancellation import CancellationStore
from app.common.errors import AppError, LeaseLost, ServiceUnavailable
from app.common.ids import new_uuid7
from app.common.lease import lease_fields
from app.common.media import MIME_TO_EXT
from app.common.pagination import PageParams
from app.common.principal import Principal
from app.common.shutdown import cancel_tasks
from app.core.clock import Clock
from app.core.config import Settings
from app.data_layer.registry import FilterSet
from app.data_layer.service import DataLayerService
from app.data_layer.storage.base import ObjectStorage
from app.llm.base import LLMClient, ModelInfo
from app.llm.registry import ModelRegistry

logger = logging.getLogger(__name__)

CANCELLED_MESSAGE = "Video task cancelled"

_PROGRESS_MIN_DELTA = 5
_PROGRESS_MIN_SECONDS = 2.0


class VideoJobRunner:
    def __init__(
        self,
        *,
        settings: Settings,
        redis: Redis,
        data_layer: DataLayerService,
        storage: ObjectStorage,
        registry: ModelRegistry,
        llm_client: LLMClient | None,
        clock: Clock,
        renderer: VideoRenderer,
        tts_provider: TTSProvider | None = None,
        slot_heartbeat: SlotLeaseHeartbeat | None = None,
    ) -> None:
        self.settings = settings
        self.redis = redis
        self.data_layer = data_layer
        self.storage = storage
        self.registry = registry
        self.llm_client = llm_client
        self.clock = clock
        self.renderer = renderer
        self.tts_provider = tts_provider
        self.slot_heartbeat = slot_heartbeat
        self.cancellation = CancellationStore(
            redis,
            ttl_seconds=settings.cancellation_ttl_seconds,
            timeout_seconds=settings.redis_operation_timeout_seconds,
        )
        self.settings.video_temp_dir.mkdir(parents=True, exist_ok=True)
        self._tasks: set[asyncio.Task[None]] = set()
        self._job_tasks: dict[UUID, asyncio.Task[None]] = {}
        self._job_slots: dict[UUID, GenerationSlot] = {}
        self._shutting_down = False

    @property
    def available(self) -> bool:
        return bool(
            self.settings.video_enabled and self.llm_client is not None and self.renderer.available
        )

    def resolve_model(self, alias: str | None) -> ModelInfo:
        if alias is not None:
            return self.registry.resolve(alias)
        return self.registry.default_for("video")

    def require_llm(self) -> LLMClient:
        if self.llm_client is None:
            raise ServiceUnavailable(
                "LLM is not configured; set OPENCODE_API_KEY or STONE_LLM_PROVIDER=mock"
            )
        return self.llm_client

    async def submit(
        self,
        principal: Principal,
        *,
        brief: str,
        inputs: ResolvedInputs,
        model: ModelInfo,
        trace_id: str | None,
        data_context: str | None = None,
        subtitles: bool = False,
        tts: bool = False,
        tts_voice: str | None = None,
        tts_rate: str | None = None,
        storyboard: bool = False,
        image_source: Literal["library", "generate"] = "library",
        card_data: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if self._shutting_down:
            raise ServiceUnavailable(
                "Application is shutting down",
                details={"reason": "shutting_down"},
            )
        generate_cards = image_source == "generate"
        card_plan = self._build_cards(brief, card_data) if generate_cards else None
        slot = await acquire_generation_slot(
            self.redis,
            key=video_slot_key(principal.user_id),
            limit=self.settings.video_max_concurrent,
            ttl_seconds=self.settings.slot_lease_ttl_seconds,
            heartbeat=self.slot_heartbeat,
            resource="video",
            timeout_seconds=self.settings.redis_operation_timeout_seconds,
        )
        if self._shutting_down:
            await slot.release()
            raise ServiceUnavailable(
                "Application is shutting down",
                details={"reason": "shutting_down"},
            )
        task: dict[str, Any] | None = None
        target = min(self.settings.video_auto_material_target, self.settings.video_max_images)
        pending_selection = (
            not generate_cards
            and self.settings.video_auto_material_enabled
            and len(inputs.images) < target
        )
        initial_selection = (
            None
            if generate_cards
            else initial_image_selection(
                user_count=len(inputs.images),
                target=target,
                selected_ids=[item.id for item in inputs.images],
                pending=pending_selection,
            )
        )
        card_payload = (
            build_card_plan_payload(
                card_plan,
                width=_even_dimension(self.settings.video_card_width),
                height=_even_dimension(self.settings.video_card_height),
            )
            if card_plan is not None
            else None
        )
        task_input: dict[str, Any] = {
            "brief": brief,
            "imageSource": image_source,
            "imageMaterialIds": [str(item.id) for item in inputs.images],
            "audioMaterialId": str(inputs.audio.id) if inputs.audio else None,
            "model": model.alias,
            "dataContext": data_context,
            "subtitles": subtitles,
            "tts": tts,
            "ttsVoice": tts_voice,
            "ttsRate": tts_rate,
            "storyboard": storyboard,
        }
        try:
            lease = lease_fields(
                owner_id=self.settings.instance_id,
                ttl_seconds=self.settings.task_lease_ttl_seconds,
                now=self.clock.now(),
            )
            task = await self.data_layer.create(
                "agent_task",
                principal.tenant_id,
                principal.user_id,
                {
                    "type": "video",
                    "input": task_input,
                    "status": "queued",
                    "trace_id": trace_id,
                    "idempotency_key": idempotency_key,
                    **lease,
                },
                trace_id=trace_id,
                allow_system_fields=True,
            )
            task_id = UUID(str(task["id"]))
            job = await self.data_layer.create(
                "video_task",
                principal.tenant_id,
                principal.user_id,
                {
                    "agent_task_id": task_id,
                    "status": "queued",
                    "brief": brief,
                    "image_source": image_source,
                    "input_material_ids": [str(item.id) for item in inputs.images],
                    "audio_material_id": inputs.audio.id if inputs.audio else None,
                    "subtitles": subtitles,
                    "tts": tts,
                    "tts_voice": tts_voice,
                    "tts_rate": tts_rate,
                    "storyboard": storyboard,
                    "image_selection": initial_selection,
                    "card_plan": card_payload,
                    "progress": 0,
                    **lease,
                },
                trace_id=trace_id,
                allow_system_fields=True,
            )
        except Exception:
            await slot.release()
            if task is not None:
                await self._mark_task_failed(
                    principal,
                    UUID(str(task["id"])),
                    "internal_error",
                    "Unable to create video task",
                    None,
                    trace_id,
                )
            raise

        job_id = UUID(str(job["id"]))
        background = asyncio.create_task(
            self._run(
                principal,
                job_id=job_id,
                task_id=task_id,
                brief=brief,
                inputs=inputs,
                model=model,
                slot=slot,
                trace_id=trace_id,
                data_context=data_context,
                subtitles=subtitles,
                tts=tts,
                tts_voice=tts_voice,
                tts_rate=tts_rate,
                storyboard=storyboard,
                image_source=image_source,
                card_plan=card_plan,
                card_payload=card_payload,
                task_input=task_input,
            )
        )
        self._tasks.add(background)
        self._job_tasks[job_id] = background
        self._job_slots[job_id] = slot
        background.add_done_callback(self._tasks.discard)
        background.add_done_callback(lambda _: self._job_tasks.pop(job_id, None))
        watcher_task = asyncio.create_task(self._watch_cancel(task_id, background))
        self._tasks.add(watcher_task)
        watcher_task.add_done_callback(self._tasks.discard)
        return task, job

    async def cancel(self, principal: Principal, job_id: UUID) -> bool:
        """Stop a local video job or signal its owning worker to stop it."""
        try:
            row = await self.data_layer.get(
                "video_task", job_id, principal.tenant_id, principal.user_id
            )
        except Exception:
            row = None

        task = self._job_tasks.pop(job_id, None)
        slot = self._job_slots.pop(job_id, None)
        active = task is not None and not task.done()
        if active and task is not None:
            task.cancel()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        if slot is not None:
            await slot.release()

        if not active and row is not None and row.get("status") in {"queued", "running"}:
            task_id = row.get("agent_task_id")
            if task_id is not None:
                await self.cancellation.request(UUID(str(task_id)))
        return active

    async def _run(
        self,
        principal: Principal,
        *,
        job_id: UUID,
        task_id: UUID,
        brief: str,
        inputs: ResolvedInputs,
        model: ModelInfo,
        slot: GenerationSlot,
        trace_id: str | None,
        data_context: str | None = None,
        subtitles: bool = False,
        tts: bool = False,
        tts_voice: str | None = None,
        tts_rate: str | None = None,
        storyboard: bool = False,
        image_source: Literal["library", "generate"] = "library",
        card_plan: CardPlan | None = None,
        card_payload: dict[str, Any] | None = None,
        task_input: dict[str, Any] | None = None,
    ) -> None:
        temp_dir = Path(
            tempfile.mkdtemp(prefix=f"video-{job_id.hex[:12]}-", dir=self.settings.video_temp_dir)
        )
        stage = "inputs"
        auto_selection: MaterialSelection | None = None
        generate_cards = image_source == "generate"
        slides = card_plan.slides if card_plan is not None else ()
        try:
            await self._set_job(
                principal, job_id, {"status": "running", "progress": 2}, trace_id=trace_id
            )
            await self._set_task_progress(principal, task_id, job_id, 2, stage, trace_id)

            audio_path, audio_duration = await self._prepare_audio(inputs, temp_dir)

            target = min(self.settings.video_auto_material_target, self.settings.video_max_images)
            auto_requested = (
                not generate_cards
                and self.settings.video_auto_material_enabled
                and len(inputs.images) < target
            )
            need = max(0, target - len(inputs.images)) if auto_requested else 0
            candidates = (
                await self._load_candidates(
                    principal,
                    excluded_ids={item.id for item in inputs.images},
                )
                if need > 0
                else []
            )
            need = min(need, len(candidates))
            planned_count = len(slides) if generate_cards else len(inputs.images) + need
            if planned_count <= 0:
                raise VideoRenderError("video_no_images", "没有可用图片")

            script_duration = (
                audio_duration
                if audio_duration is not None
                else planned_count * self.settings.video_default_image_seconds
            )

            stage = "script"
            script = await self._generate_script(
                brief,
                image_count=planned_count,
                has_audio=audio_path is not None,
                duration_seconds=script_duration,
                model=model,
                data_context=data_context,
                subtitles=subtitles,
                tts=tts,
            )
            await self._set_job(
                principal,
                job_id,
                {"script": script, "progress": 20},
                trace_id=trace_id,
            )
            await self._set_task_progress(principal, task_id, job_id, 20, stage, trace_id)

            tts_text = ""
            if tts:
                if audio_path is not None:
                    raise VideoRenderError(
                        "video_invalid_media",
                        "Uploaded audio and TTS cannot be used together",
                    )
                if self.tts_provider is None or not self.tts_provider.available:
                    raise VideoRenderError("video_tts_unavailable", "TTS provider is not available")
                tts_text = clean_script(script)
                if not tts_text:
                    raise VideoRenderError("video_tts_failed", "模型未生成可朗读的脚本")

            async def synthesize_voiceover() -> tuple[Path, float, list[SpeechBoundary]]:
                provider = self.tts_provider
                assert provider is not None
                voice_path = temp_dir / f"voice{provider.output_suffix}"
                try:
                    speech_boundaries = await provider.synthesize(
                        tts_text,
                        voice_path,
                        voice=tts_voice,
                        rate=tts_rate,
                    )
                except TTSError as exc:
                    raise VideoRenderError(exc.code, exc.message) from exc
                try:
                    duration = await self.renderer.probe_audio_duration(voice_path)
                except VideoRenderError as exc:
                    raise VideoRenderError("video_tts_failed", "生成的配音无法读取") from exc
                return voice_path, duration, speech_boundaries

            async def select_materials() -> MaterialSelection | None:
                if need <= 0:
                    return None
                return await self._select_materials_safe(
                    brief,
                    script,
                    candidates,
                    selected_filenames=[item.filename or "" for item in inputs.images],
                    need=need,
                    model=model,
                    job_id=job_id,
                )

            async def render_cards_safe() -> list[Path]:
                if card_plan is None:
                    raise VideoRenderError("video_cards_empty", "没有可用于生成卡片的客户数据")
                return await asyncio.to_thread(
                    write_cards,
                    slides,
                    temp_dir,
                    width=self.settings.video_card_width,
                    height=self.settings.video_card_height,
                    font_path=self.settings.video_card_font_path,
                )

            cards_task = asyncio.create_task(render_cards_safe()) if generate_cards else None
            selection_task = asyncio.create_task(select_materials()) if need > 0 else None
            tts_task = asyncio.create_task(synthesize_voiceover()) if tts else None
            boundaries: list[SpeechBoundary] = []
            storyboard_ranges: list[ShotRange] | None = None
            try:
                if cards_task is not None:
                    image_paths = await cards_task
                    width = _even_dimension(self.settings.video_card_width)
                    height = _even_dimension(self.settings.video_card_height)
                    if card_payload is not None:
                        await self._set_job(
                            principal,
                            job_id,
                            {"progress": 26, "card_plan": card_payload},
                            trace_id=trace_id,
                        )
                    await self._set_task_progress(principal, task_id, job_id, 26, "cards", trace_id)
                else:
                    if selection_task is not None:
                        auto_selection = await selection_task
                    auto_materials = tuple(
                        _as_resolved(candidate)
                        for candidate in (
                            auto_selection.picked if auto_selection is not None else ()
                        )
                    )
                    final_images = (*inputs.images, *auto_materials)
                    if not final_images:
                        raise VideoRenderError("video_no_images", "没有可用图片")
                    image_paths = await self._download_materials(final_images, temp_dir)
                    first_width, first_height = await self.renderer.probe_image(image_paths[0])
                    width, height = even_dimensions(
                        first_width, first_height, self.settings.video_max_edge
                    )
                    if auto_requested:
                        selection_payload = build_image_selection(
                            user_count=len(inputs.images),
                            target=target,
                            candidate_count=len(candidates),
                            selected_ids=[item.id for item in final_images],
                            auto_material_ids=[item.id for item in auto_materials],
                            source=auto_selection.source if auto_selection is not None else "none",
                        )
                        await self._persist_selection(
                            principal,
                            job_id,
                            task_id,
                            final_images,
                            selection_payload,
                            trace_id,
                            task_input or {},
                        )
                if tts_task is not None:
                    audio_path, audio_duration, boundaries = await tts_task
            finally:
                pending = [
                    task
                    for task in (cards_task, selection_task, tts_task)
                    if task is not None and not task.done()
                ]
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

            # Data cards are chapter slides: sentence-driven shot timing would
            # make some cards flash for a fraction of a second. Even pacing is
            # the better rhythm, so storyboard is not applied in card mode.
            apply_storyboard = storyboard and not generate_cards
            storyboard_sentences = split_sentences(script) if apply_storyboard else []
            max_shots = (
                min(
                    len(storyboard_sentences),
                    len(image_paths),
                    self.settings.video_storyboard_max_shots,
                )
                if apply_storyboard
                else 0
            )
            stage = (
                "storyboard"
                if apply_storyboard
                else ("tts" if tts else ("cards" if generate_cards else stage))
            )
            await self._set_task_progress(
                principal,
                task_id,
                job_id,
                26 if (auto_requested or generate_cards) else 20,
                stage,
                trace_id,
            )

            async def generate_storyboard_safe() -> list[ShotRange] | None:
                try:
                    return await self._generate_storyboard(
                        brief,
                        script,
                        storyboard_sentences,
                        image_count=len(image_paths),
                        max_shots=max_shots,
                        model=model,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.warning(
                        "video storyboard generation failed",
                        exc_info=True,
                        extra={"job_id": str(job_id)},
                    )
                    return None

            story_task = asyncio.create_task(generate_storyboard_safe()) if max_shots > 0 else None
            if story_task is not None:
                try:
                    storyboard_ranges = await story_task
                finally:
                    if not story_task.done():
                        story_task.cancel()
                        await asyncio.gather(story_task, return_exceptions=True)

            total_duration = (
                audio_duration
                if audio_duration is not None
                else len(image_paths) * self.settings.video_default_image_seconds
            )
            timing = Timing("none", (), ())
            if subtitles or apply_storyboard:
                timing = build_timing(
                    script,
                    total_duration,
                    boundaries if tts else None,
                )

            plan: StoryboardPlan | None = None
            if apply_storyboard:
                if storyboard_ranges is not None and timing.sentences:
                    plan = build_llm_plan(
                        storyboard_ranges,
                        timing,
                        total_duration,
                        len(image_paths),
                    )
                else:
                    plan = build_fallback_plan(timing, total_duration, len(image_paths))
                durations = flatten_image_durations(plan, total_duration)
                if len(durations) != len(image_paths):
                    plan = build_fallback_plan(timing, total_duration, len(image_paths))
                    durations = flatten_image_durations(plan, total_duration)
                if len(durations) != len(image_paths):
                    durations = plan_image_durations(
                        len(image_paths),
                        audio_duration,
                        self.settings.video_default_image_seconds,
                    )
                    total_duration = sum(durations)
            else:
                durations = plan_image_durations(
                    len(image_paths),
                    audio_duration,
                    self.settings.video_default_image_seconds,
                )
                total_duration = sum(durations)

            planning_update: dict[str, Any] = {"progress": 32}
            if timing.source != "none":
                planning_update["subtitle_timing"] = _timing_payload(timing)
            if plan is not None:
                planning_update["storyboard_plan"] = _plan_payload(plan)
            await self._set_job(principal, job_id, planning_update, trace_id=trace_id)
            await self._set_task_progress(principal, task_id, job_id, 32, stage, trace_id)

            subtitle_path: Path | None = None
            if subtitles:
                try:
                    cues = list(timing.cues)
                    if cues:
                        subtitle_path = temp_dir / "subtitles.ass"
                        write_ass(
                            cues,
                            subtitle_path,
                            width=width,
                            height=height,
                            font=self.settings.video_subtitle_font,
                        )
                    else:
                        logger.warning(
                            "video script produced no subtitle cues",
                            extra={"job_id": str(job_id)},
                        )
                except OSError as exc:
                    raise VideoRenderError(
                        "video_subtitles_failed", "Unable to write subtitle file"
                    ) from exc

            stage = "rendering"
            await self._set_task_progress(principal, task_id, job_id, 32, stage, trace_id)
            output_path = temp_dir / "out.mp4"
            spec = RenderSpec(
                images=tuple(image_paths),
                audio=audio_path,
                output=output_path,
                width=width,
                height=height,
                duration=total_duration,
                image_durations=durations,
                has_audio=audio_path is not None,
                fps=self.settings.video_fps,
                crf=self.settings.video_crf,
                preset=self.settings.video_preset,
                subtitles=subtitle_path,
            )
            last_progress = {"value": -100, "at": 0.0}

            async def on_progress(percent: int) -> None:
                mapped = min(95, 32 + int(percent * 0.63))
                now = time.monotonic()
                if (
                    mapped - last_progress["value"] < _PROGRESS_MIN_DELTA
                    and now - last_progress["at"] < _PROGRESS_MIN_SECONDS
                ):
                    return
                last_progress["value"] = mapped
                last_progress["at"] = now
                await self._set_job(principal, job_id, {"progress": mapped}, trace_id=trace_id)
                await self._set_task_progress(
                    principal, task_id, job_id, mapped, "rendering", trace_id
                )

            progress_cb: ProgressCallback = on_progress
            await self.renderer.render(spec, progress_cb)

            output_size = output_path.stat().st_size
            if output_size > self.settings.video_output_max_bytes:
                raise VideoRenderError(
                    "video_output_too_large",
                    f"Rendered video exceeds {self.settings.video_output_max_bytes} bytes",
                )

            stage = "uploading"
            await self._set_job(principal, job_id, {"progress": 97}, trace_id=trace_id)
            await self._set_task_progress(principal, task_id, job_id, 97, stage, trace_id)
            now = self.clock.now()
            storage_key = (
                f"{principal.tenant_id}/{principal.user_id}/{now:%Y/%m}/{new_uuid7().hex}.mp4"
            )
            checksum = await asyncio.to_thread(_sha256_file, output_path)
            with output_path.open("rb") as handle:
                await self.storage.put_stream(storage_key, handle, "video/mp4", output_size)
            audio_source = "tts" if tts else ("upload" if audio_path is not None else "none")
            auto_image_count = len(auto_selection.picked) if auto_selection is not None else 0
            image_selection_source = auto_selection.source if auto_selection is not None else "none"
            try:
                material = await self.data_layer.create(
                    "material",
                    principal.tenant_id,
                    principal.user_id,
                    {
                        "type": "video",
                        "storage_key": storage_key,
                        "filename": f"{_safe_filename(brief)}.mp4",
                        "mime_type": "video/mp4",
                        "size_bytes": output_size,
                        "checksum": checksum,
                        "source": "agent_generated",
                        "meta": {
                            "width": width,
                            "height": height,
                            "durationSeconds": round(total_duration, 3),
                            "hasAudio": audio_path is not None,
                            "hasSubtitles": subtitle_path is not None,
                            "hasTts": tts,
                            "ttsVoice": tts_voice,
                            "ttsRate": tts_rate,
                            "audioSource": audio_source,
                            "hasStoryboard": plan is not None,
                            "storyboardSource": plan.source if plan is not None else None,
                            "timingSource": timing.source,
                            "shotCount": len(plan.shots) if plan is not None else 0,
                            "cueCount": len(timing.cues),
                            "autoImageCount": auto_image_count,
                            "imageSelectionSource": image_selection_source,
                            "imageSource": image_source,
                            "cardCount": len(slides) if generate_cards else 0,
                        },
                    },
                    trace_id=trace_id,
                )
            except Exception:
                await self.storage.delete(storage_key)
                raise

            material_id = UUID(str(material["id"]))
            await self._set_job(
                principal,
                job_id,
                {
                    "status": "completed",
                    "progress": 100,
                    "output_storage_key": storage_key,
                    "output_material_id": material_id,
                    "error": None,
                },
                trace_id=trace_id,
            )
            await self.data_layer.update(
                "agent_task",
                task_id,
                principal.tenant_id,
                principal.user_id,
                {
                    "status": "completed",
                    "result": {
                        "resultId": str(job_id),
                        "outputMaterialId": str(material_id),
                        "model": model.alias,
                        "durationSeconds": round(total_duration, 3),
                        "width": width,
                        "height": height,
                        "imageCount": len(image_paths),
                        "hasAudio": audio_path is not None,
                        "hasSubtitles": subtitle_path is not None,
                        "hasTts": tts,
                        "ttsVoice": tts_voice,
                        "ttsRate": tts_rate,
                        "audioSource": audio_source,
                        "hasStoryboard": plan is not None,
                        "storyboardSource": plan.source if plan is not None else None,
                        "timingSource": timing.source,
                        "shotCount": len(plan.shots) if plan is not None else 0,
                        "cueCount": len(timing.cues),
                        "autoImageCount": auto_image_count,
                        "imageSelectionSource": image_selection_source,
                        "imageSource": image_source,
                        "cardCount": len(slides) if generate_cards else 0,
                        "progress": 100,
                        "stage": "completed",
                    },
                },
                trace_id=trace_id,
                expected=self._lease_expected(),
            )
        except asyncio.CancelledError:
            await self._fail(principal, job_id, task_id, "cancelled", CANCELLED_MESSAGE, trace_id)
            raise
        except VideoRenderError as exc:
            await self._fail(principal, job_id, task_id, exc.code, exc.message, trace_id)
        except AppError as exc:
            await self._fail(principal, job_id, task_id, exc.code, exc.message, trace_id)
        except Exception:
            logger.exception("video job failed", extra={"job_id": str(job_id)})
            await self._fail(
                principal, job_id, task_id, "internal_error", "Video task failed", trace_id
            )
        finally:
            await slot.release()
            self._job_slots.pop(job_id, None)
            await asyncio.to_thread(shutil.rmtree, temp_dir, True)

    def _build_cards(self, brief: str, card_data: dict[str, Any] | None) -> CardPlan:
        plan = build_card_plan(
            card_data or {},
            brief=brief,
            max_cards=self.settings.video_max_images,
            today=self.clock.now().date(),
        )
        if not plan.slides:
            raise VideoRenderError("video_cards_empty", "没有可用于生成卡片的客户数据")
        return plan

    async def _prepare_audio(
        self,
        inputs: ResolvedInputs,
        temp_dir: Path,
    ) -> tuple[Path | None, float | None]:
        if inputs.audio is None:
            return None, None
        suffix = MIME_TO_EXT.get((inputs.audio.mime_type or "").lower(), ".bin")
        audio_path = temp_dir / f"voice{suffix}"
        await self.storage.get_to_file(inputs.audio.storage_key, audio_path)
        duration = await self.renderer.probe_audio_duration(audio_path)
        return audio_path, duration

    async def _download_materials(
        self,
        materials: Sequence[ResolvedMaterial],
        temp_dir: Path,
    ) -> list[Path]:
        paths: list[Path] = []
        for index, item in enumerate(materials):
            suffix = MIME_TO_EXT.get((item.mime_type or "").lower(), ".img")
            path = temp_dir / f"img_{index}{suffix}"
            await self.storage.get_to_file(item.storage_key, path)
            paths.append(path)
        return paths

    async def _load_candidates(
        self,
        principal: Principal,
        *,
        excluded_ids: set[UUID],
    ) -> list[MaterialCandidate]:
        result = await self.data_layer.list(
            "material",
            principal.tenant_id,
            principal.user_id,
            PageParams(limit=self.settings.video_auto_material_candidates),
            FilterSet(equals={"type": "image"}),
        )
        return filter_candidates(
            result.items,
            excluded_ids=excluded_ids,
            max_bytes=self.settings.upload_limit_for("image"),
            limit=self.settings.video_auto_material_candidates,
        )

    async def _select_materials_safe(
        self,
        brief: str,
        script: str,
        candidates: Sequence[MaterialCandidate],
        *,
        selected_filenames: Sequence[str],
        need: int,
        model: ModelInfo,
        job_id: UUID,
    ) -> MaterialSelection:
        max_pick = min(need, len(candidates))
        if max_pick <= 0:
            return MaterialSelection(picked=(), source="fallback")
        source: SelectionSource = "llm"
        try:
            raw = await asyncio.wait_for(
                self._collect_material_selection(
                    brief,
                    script,
                    candidates,
                    selected_filenames=selected_filenames,
                    max_pick=max_pick,
                    model=model,
                ),
                timeout=self.settings.video_material_timeout_seconds,
            )
            indexes = parse_material_selection(
                raw,
                candidate_count=len(candidates),
                max_pick=max_pick,
            )
            if indexes is None:
                indexes = fallback_indexes(len(candidates), max_pick)
                source = "fallback"
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning(
                "video material selection failed",
                exc_info=True,
                extra={"job_id": str(job_id)},
            )
            indexes = fallback_indexes(len(candidates), max_pick)
            source = "fallback"
        return MaterialSelection(
            picked=tuple(candidates[index] for index in indexes),
            source=source,
        )

    async def _collect_material_selection(
        self,
        brief: str,
        script: str,
        candidates: Sequence[MaterialCandidate],
        *,
        selected_filenames: Sequence[str],
        max_pick: int,
        model: ModelInfo,
    ) -> str:
        llm = self.require_llm()
        messages = build_material_messages(
            brief,
            script,
            candidates,
            selected_filenames=selected_filenames,
            max_pick=max_pick,
        )
        parts: list[str] = []
        async for delta in llm.stream_chat(
            messages,
            model=model,
            temperature=self.settings.llm_temperature,
            max_tokens=self.settings.video_material_max_tokens,
        ):
            parts.append(delta)
        return "".join(parts)

    async def _persist_selection(
        self,
        principal: Principal,
        job_id: UUID,
        task_id: UUID,
        final_images: Sequence[ResolvedMaterial],
        payload: dict[str, Any],
        trace_id: str | None,
        task_input: dict[str, Any],
    ) -> None:
        ids = [str(item.id) for item in final_images]
        await self._set_job(
            principal,
            job_id,
            {
                "progress": 26,
                "input_material_ids": ids,
                "image_selection": payload,
            },
            trace_id=trace_id,
        )
        await self._set_task_progress(principal, task_id, job_id, 26, "materials", trace_id)
        try:
            await self.data_layer.update(
                "agent_task",
                task_id,
                principal.tenant_id,
                principal.user_id,
                {"input": {**task_input, "imageMaterialIds": ids, "imageSelection": payload}},
                trace_id=trace_id,
                audit=False,
                publish_event=False,
                expected=self._lease_expected(),
            )
        except LeaseLost:
            raise
        except Exception:  # pragma: no cover - defensive
            logger.warning("failed to update agent_task input", exc_info=True)

    async def _generate_script(
        self,
        brief: str,
        *,
        image_count: int,
        has_audio: bool,
        duration_seconds: float,
        model: ModelInfo,
        data_context: str | None = None,
        subtitles: bool = False,
        tts: bool = False,
    ) -> str:
        llm = self.require_llm()
        messages = build_script_messages(
            brief,
            image_count=image_count,
            has_audio=has_audio,
            duration_seconds=duration_seconds,
            data_context=data_context,
            subtitles=subtitles,
            tts=tts,
        )
        parts: list[str] = []
        async for delta in llm.stream_chat(
            messages,
            model=model,
            temperature=self.settings.llm_temperature,
            max_tokens=self.settings.video_script_max_tokens,
        ):
            parts.append(delta)
        script = "".join(parts).strip()
        if not script:
            raise VideoRenderError("video_script_failed", "模型未生成口播脚本")
        return script

    async def _generate_storyboard(
        self,
        brief: str,
        script: str,
        sentences: list[str],
        *,
        image_count: int,
        max_shots: int,
        model: ModelInfo,
    ) -> list[ShotRange] | None:
        if not sentences or max_shots <= 0:
            return None
        llm = self.require_llm()
        messages = build_storyboard_messages(
            brief,
            script,
            sentences,
            image_count=image_count,
            max_shots=max_shots,
        )
        parts: list[str] = []
        async for delta in llm.stream_chat(
            messages,
            model=model,
            temperature=self.settings.llm_temperature,
            max_tokens=self.settings.video_storyboard_max_tokens,
        ):
            parts.append(delta)
        return parse_storyboard(
            "".join(parts),
            sentence_count=len(sentences),
            max_shots=max_shots,
        )

    def _lease_expected(self) -> dict[str, Any]:
        return {
            "owner_id": self.settings.instance_id,
            "status": ("queued", "running"),
        }

    async def _set_job(
        self,
        principal: Principal,
        job_id: UUID,
        data: dict[str, Any],
        *,
        trace_id: str | None,
        final: bool = False,
    ) -> None:
        try:
            await self.data_layer.update(
                "video_task",
                job_id,
                principal.tenant_id,
                principal.user_id,
                data,
                trace_id=trace_id,
                audit=final,
                publish_event=final,
                expected=self._lease_expected(),
            )
        except LeaseLost:
            raise
        except Exception:  # pragma: no cover - defensive
            logger.warning("failed to update video_task", exc_info=True)

    async def _set_task_progress(
        self,
        principal: Principal,
        task_id: UUID,
        job_id: UUID,
        progress: int,
        stage: str,
        trace_id: str | None,
    ) -> None:
        try:
            await self.data_layer.update(
                "agent_task",
                task_id,
                principal.tenant_id,
                principal.user_id,
                {
                    "result": {
                        "videoTaskId": str(job_id),
                        "progress": progress,
                        "stage": stage,
                    }
                },
                trace_id=trace_id,
                audit=False,
                publish_event=False,
                expected=self._lease_expected(),
            )
        except LeaseLost:
            raise
        except Exception:  # pragma: no cover - defensive
            logger.warning("failed to update video agent_task progress", exc_info=True)

    async def _fail(
        self,
        principal: Principal,
        job_id: UUID,
        task_id: UUID,
        code: str,
        message: str,
        trace_id: str | None,
    ) -> None:
        try:
            await self.data_layer.update(
                "video_task",
                job_id,
                principal.tenant_id,
                principal.user_id,
                {"status": "failed", "error": message},
                trace_id=trace_id,
                expected=self._lease_expected(),
            )
        except Exception:  # pragma: no cover - defensive
            logger.warning("failed to mark video_task failed", exc_info=True)
        await self._mark_task_failed(principal, task_id, code, message, job_id, trace_id)

    async def _mark_task_failed(
        self,
        principal: Principal,
        task_id: UUID,
        code: str,
        message: str,
        job_id: UUID | None,
        trace_id: str | None,
    ) -> None:
        try:
            await self.data_layer.update(
                "agent_task",
                task_id,
                principal.tenant_id,
                principal.user_id,
                {
                    "status": "failed",
                    "result": {
                        "error": code,
                        "message": message,
                        "videoTaskId": str(job_id) if job_id is not None else None,
                    },
                },
                trace_id=trace_id,
                expected=self._lease_expected(),
            )
        except Exception:  # pragma: no cover - defensive
            logger.warning("failed to mark video agent_task failed", exc_info=True)

    async def _watch_cancel(self, task_id: UUID, target: asyncio.Task[None]) -> None:
        """Cancel the local render when another worker requests it."""
        wake = asyncio.Event()
        target.add_done_callback(lambda _: wake.set())
        warned = False
        while not target.done():
            try:
                requested = await self.cancellation.requested(task_id)
            except Exception:
                if not warned:
                    warned = True
                    logger.warning(
                        "failed to read video cancellation signal",
                        extra={"task_id": str(task_id)},
                        exc_info=True,
                    )
                requested = False

            if requested:
                metrics.TASK_CANCEL_OBSERVED.labels(type="video").inc()
                try:
                    await self.cancellation.clear(task_id)
                except Exception:
                    logger.warning(
                        "failed to clear video cancellation signal",
                        extra={"task_id": str(task_id)},
                        exc_info=True,
                    )
                if not target.done():
                    target.cancel()
                return

            try:
                await asyncio.wait_for(
                    wake.wait(),
                    timeout=self.settings.cancellation_poll_seconds,
                )
            except TimeoutError:
                pass

    async def wait_idle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def shutdown(self, *, timeout_seconds: float | None = None) -> None:
        self._shutting_down = True
        tasks = set(self._tasks)
        await cancel_tasks("video runner", tasks, timeout_seconds)
        self._tasks.clear()


def _as_resolved(candidate: MaterialCandidate) -> ResolvedMaterial:
    return ResolvedMaterial(
        id=candidate.id,
        type="image",
        storage_key=candidate.storage_key,
        mime_type=candidate.mime_type,
        filename=candidate.filename,
        size_bytes=candidate.size_bytes,
    )


def _even_dimension(value: int) -> int:
    return max(2, value - value % 2)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_filename(brief: str) -> str:
    cleaned = "".join(char for char in brief[:32] if char not in '\\/:*?"<>|').strip()
    return cleaned or "video"


def _timing_payload(timing: Timing) -> dict[str, Any]:
    return {
        "source": timing.source,
        "cues": [{"start": cue.start, "end": cue.end, "text": cue.text} for cue in timing.cues],
        "words": [
            {"start": word.start, "end": word.end, "text": word.text} for word in timing.words
        ],
    }


def _plan_payload(plan: StoryboardPlan) -> dict[str, Any]:
    return {
        "source": plan.source,
        "shots": [
            {
                "index": shot.index,
                "sentenceStart": shot.sentence_start,
                "sentenceEnd": shot.sentence_end,
                "start": shot.start,
                "end": shot.end,
                "duration": round(shot.end - shot.start, 3),
                "visual": shot.visual,
                "text": shot.text,
                "imageIndexes": list(shot.image_indexes),
            }
            for shot in plan.shots
        ],
    }
