"""Research agent service: search + prompt + streaming generation + persistence."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from app.agents.generation import GenerationRunner, GenerationSpec
from app.agents.research.prompts import build_messages
from app.agents.research.schemas import ResearchRequest
from app.common.principal import Principal
from app.core.config import Settings
from app.data_layer.service import DataLayerService
from app.llm.base import ModelInfo, PreparedGeneration
from app.tools.search.base import SearchProvider, SearchUnavailable


class ResearchService:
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
        return self.runner.resolve_model("research", alias)

    async def start(
        self,
        principal: Principal,
        request: ResearchRequest,
        trace_id: str | None,
    ) -> AsyncIterator[str]:
        model = self.validate_model(request.model)
        self.runner.require_llm()
        slot = await self.runner.acquire_slot(principal)

        async def prepare() -> PreparedGeneration:
            results = []
            degraded = False
            if request.use_search:
                try:
                    results = await self.search.search(
                        request.topic,
                        limit=self.settings.search_limit,
                        engines=self.settings.search_engine_list,
                    )
                except SearchUnavailable:
                    degraded = True
            if not results:
                degraded = True
            return PreparedGeneration(
                messages=build_messages(request.topic, results, degraded=degraded),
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
            summary = text.strip().split("\n\n", 1)[0][:300]
            return await self.data_layer.create(
                "research_report",
                principal.tenant_id,
                principal.user_id,
                {
                    "title": request.topic[:80],
                    "topic": request.topic,
                    "summary": summary,
                    "content_md": text,
                    "citations": prepared.citations,
                    "sources": prepared.sources,
                },
                trace_id=trace_id,
            )

        spec = GenerationSpec(
            intent="research",
            task_input={"topic": request.topic},
            prepare=prepare,
            persist=persist,
        )
        try:
            task = await self.runner.create_task(principal, spec, model, trace_id)
        except Exception:
            await slot.release()
            raise
        return self.runner.stream(spec, principal, model, task, slot, trace_id)
