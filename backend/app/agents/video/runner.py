"""Async video job runner: script generation + ffmpeg rendering."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from app.agents.generation import GenerationSlot, acquire_generation_slot
from app.agents.video.prompts import build_script_messages
from app.agents.video.renderer import (
    ProgressCallback,
    RenderSpec,
    VideoRenderer,
    VideoRenderError,
    even_dimensions,
    plan_image_durations,
)
from app.agents.video.subtitles import build_cues, clean_script, write_ass
from app.agents.video.tts import TTSError, TTSProvider
from app.agents.video.types import ResolvedInputs
from app.common.errors import AppError, ServiceUnavailable
from app.common.ids import new_uuid7
from app.common.media import MIME_TO_EXT
from app.common.principal import Principal
from app.core.clock import Clock
from app.core.config import Settings
from app.data_layer.service import DataLayerService
from app.data_layer.storage.base import ObjectStorage
from app.llm.base import LLMClient, ModelInfo
from app.llm.registry import ModelRegistry

logger = logging.getLogger(__name__)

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
        self.settings.video_temp_dir.mkdir(parents=True, exist_ok=True)
        self._tasks: set[asyncio.Task[None]] = set()
        self._job_tasks: dict[UUID, asyncio.Task[None]] = {}
        self._job_slots: dict[UUID, GenerationSlot] = {}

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
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        slot = await acquire_generation_slot(
            self.redis,
            key=f"video:active:{principal.user_id}",
            limit=self.settings.video_max_concurrent,
        )
        task: dict[str, Any] | None = None
        try:
            task = await self.data_layer.create(
                "agent_task",
                principal.tenant_id,
                principal.user_id,
                {
                    "type": "video",
                    "input": {
                        "brief": brief,
                        "imageMaterialIds": [str(item.id) for item in inputs.images],
                        "audioMaterialId": str(inputs.audio.id) if inputs.audio else None,
                        "model": model.alias,
                        "dataContext": data_context,
                        "subtitles": subtitles,
                        "tts": tts,
                    },
                    "status": "queued",
                    "trace_id": trace_id,
                },
                trace_id=trace_id,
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
                    "input_material_ids": [str(item.id) for item in inputs.images],
                    "audio_material_id": inputs.audio.id if inputs.audio else None,
                    "subtitles": subtitles,
                    "tts": tts,
                    "progress": 0,
                },
                trace_id=trace_id,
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
            )
        )
        self._tasks.add(background)
        self._job_tasks[job_id] = background
        self._job_slots[job_id] = slot
        background.add_done_callback(self._tasks.discard)
        background.add_done_callback(lambda _: self._job_tasks.pop(job_id, None))
        return task, job

    async def cancel(self, principal: Principal, job_id: UUID) -> bool:
        """Cancel a running video job and release its concurrency slot."""
        task = self._job_tasks.pop(job_id, None)
        slot = self._job_slots.pop(job_id, None)
        active = task is not None and not task.done()
        if active and task is not None:
            task.cancel()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        try:
            row = await self.data_layer.get(
                "video_task", job_id, principal.tenant_id, principal.user_id
            )
        except Exception:
            row = None
        if row is not None and row.get("status") in {"queued", "running"}:
            task_id = row.get("agent_task_id")
            if task_id is not None:
                await self._fail(
                    principal,
                    job_id,
                    UUID(str(task_id)),
                    "cancelled",
                    "Video task cancelled",
                    None,
                )
        if slot is not None:
            await slot.release()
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
    ) -> None:
        temp_dir = Path(
            tempfile.mkdtemp(prefix=f"video-{job_id.hex[:12]}-", dir=self.settings.video_temp_dir)
        )
        stage = "inputs"
        try:
            await self._set_job(
                principal, job_id, {"status": "running", "progress": 2}, trace_id=trace_id
            )
            await self._set_task_progress(principal, task_id, job_id, 2, stage, trace_id)

            image_paths = await self._download_inputs(inputs, temp_dir)
            first_width, first_height = await self.renderer.probe_image(image_paths[0])
            width, height = even_dimensions(first_width, first_height, self.settings.video_max_edge)
            audio_path: Path | None = None
            if inputs.audio is not None:
                suffix = MIME_TO_EXT.get((inputs.audio.mime_type or "").lower(), ".bin")
                audio_path = temp_dir / f"voice{suffix}"
                await self.storage.get_to_file(inputs.audio.storage_key, audio_path)
                audio_duration: float | None = await self.renderer.probe_audio_duration(audio_path)
            else:
                audio_duration = None
            script_duration = (
                audio_duration
                if audio_duration is not None
                else len(image_paths) * self.settings.video_default_image_seconds
            )

            stage = "script"
            script = await self._generate_script(
                brief,
                image_count=len(image_paths),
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

            if tts:
                if audio_path is not None:
                    raise VideoRenderError(
                        "video_invalid_media",
                        "Uploaded audio and TTS cannot be used together",
                    )
                if self.tts_provider is None or not self.tts_provider.available:
                    raise VideoRenderError("video_tts_unavailable", "TTS provider is not available")
                stage = "tts"
                await self._set_task_progress(principal, task_id, job_id, 20, stage, trace_id)
                tts_text = clean_script(script)
                if not tts_text:
                    raise VideoRenderError("video_tts_failed", "模型未生成可朗读的脚本")
                tts_path = temp_dir / f"voice{self.tts_provider.output_suffix}"
                try:
                    await self.tts_provider.synthesize(tts_text, tts_path)
                except TTSError as exc:
                    raise VideoRenderError(exc.code, exc.message) from exc
                audio_path = tts_path
                try:
                    audio_duration = await self.renderer.probe_audio_duration(tts_path)
                except VideoRenderError as exc:
                    raise VideoRenderError("video_tts_failed", "生成的配音无法读取") from exc

            durations = plan_image_durations(
                len(image_paths),
                audio_duration,
                self.settings.video_default_image_seconds,
            )
            total_duration = sum(durations)

            subtitle_path: Path | None = None
            if subtitles:
                try:
                    cues = build_cues(script, total_duration)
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
            await self._set_task_progress(principal, task_id, job_id, 20, stage, trace_id)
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
                mapped = min(95, 20 + int(percent * 0.75))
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
                            "audioSource": audio_source,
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
                        "audioSource": audio_source,
                        "progress": 100,
                        "stage": "completed",
                    },
                },
                trace_id=trace_id,
            )
        except asyncio.CancelledError:
            await self._fail(
                principal, job_id, task_id, "cancelled", "Video task cancelled", trace_id
            )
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

    async def _download_inputs(
        self,
        inputs: ResolvedInputs,
        temp_dir: Path,
    ) -> list[Path]:
        paths: list[Path] = []
        for index, item in enumerate(inputs.images):
            suffix = MIME_TO_EXT.get((item.mime_type or "").lower(), ".img")
            path = temp_dir / f"img_{index}{suffix}"
            await self.storage.get_to_file(item.storage_key, path)
            paths.append(path)
        return paths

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
            )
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
            )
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
            )
        except Exception:  # pragma: no cover - defensive
            logger.warning("failed to mark video agent_task failed", exc_info=True)

    async def wait_idle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def shutdown(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_filename(brief: str) -> str:
    cleaned = "".join(char for char in brief[:32] if char not in '\\/:*?"<>|').strip()
    return cleaned or "video"
