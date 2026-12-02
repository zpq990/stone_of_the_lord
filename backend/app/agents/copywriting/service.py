"""Copywriting agent service: search + prompt + streaming generation + persistence."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from app.agents.copywriting.prompts import build_messages
from app.agents.copywriting.schemas import CopywritingRequest
from app.agents.generation import GenerationRunner, GenerationSpec
from app.common.principal import Principal
from app.core.config import Settings
from app.data_layer.service import DataLayerService
from app.llm.base import ModelInfo, PreparedGeneration
from app.tools.search.base import SearchProvider, SearchUnavailable


class CopywritingService:
    def __init__(
        self,
        *,
        settings: Settings,
        data_layer: DataLayerService,
        search: SearchProvider,
        runner: GenerationRunner,
    ) -> None:
        self.settings = settings
        self.data_layer = data_layer
        self.search = search
        self.runner = runner

    def validate_model(self, alias: str | None) -> ModelInfo:
        return self.runner.resolve_model("copywriting", alias)

    async def start(
        self,
        principal: Principal,
        request: CopywritingRequest,
        trace_id: str | None,
    ) -> AsyncIterator[str]:
        model = self.validate_model(request.model)
        self.runner.require_llm()
        slot = await self.runner.acquire_slot(principal)
        query = " ".join(
            part for part in (request.purpose, request.style or "", request.audience or "") if part
        )

        async def prepare() -> PreparedGeneration:
            results = []
            degraded = False
            if request.use_search:
                try:
                    results = await self.search.search(
                        query,
                        limit=self.settings.search_limit,
                        engines=self.settings.search_engine_list,
                    )
                except SearchUnavailable:
                    degraded = True
            if not results:
                degraded = True
            return PreparedGeneration(
                messages=build_messages(
                    purpose=request.purpose,
                    style=request.style,
                    audience=request.audience,
                    platforms=request.platforms,
                    results=results,
                    degraded=degraded,
                ),
                citations=[{"title": result.title, "url": result.url} for result in results],
                sources=[
                    {
                        "title": result.title,
                        "url": result.url,
                        "snippet": result.snippet,
                    }
                    for result in results
                ],
                degraded=degraded,
            )

        async def persist(text: str, prepared: PreparedGeneration) -> dict[str, Any]:
            return await self.data_layer.create(
                "copywriting",
                principal.tenant_id,
                principal.user_id,
                {
                    "purpose": request.purpose,
                    "style": request.style,
                    "audience": request.audience,
                    "content_md": text,
                    "citations": prepared.citations,
                    "platforms": request.platforms,
                },
                trace_id=trace_id,
            )

        spec = GenerationSpec(
            intent="copywriting",
            task_input={
                "purpose": request.purpose,
                "style": request.style,
                "audience": request.audience,
                "platforms": request.platforms,
            },
            prepare=prepare,
            persist=persist,
        )
        try:
            task = await self.runner.create_task(principal, spec, model, trace_id)
        except Exception:
            await slot.release()
            raise
        return self.runner.stream(spec, principal, model, task, slot, trace_id)
