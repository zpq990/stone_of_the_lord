"""Copywriting agent service: search + history + retrieval + generation."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from app.agents.copywriting.prompts import build_messages
from app.agents.copywriting.schemas import CopywritingRequest
from app.agents.generation import (
    GenerationRunner,
    GenerationSlot,
    GenerationSpec,
    prime_stream,
)
from app.common.principal import Principal
from app.core.config import Settings
from app.data_layer.service import DataLayerService
from app.llm.base import ModelInfo, PreparedGeneration
from app.retrieval.service import RetrievalResult, RetrievalService
from app.tools.search.tool import SearchArgs, SearchOutcome, SearchScope, SearchTool


class CopywritingService:
    def __init__(
        self,
        *,
        settings: Settings,
        data_layer: DataLayerService,
        search: SearchTool,
        runner: GenerationRunner,
        retrieval: RetrievalService | None = None,
    ) -> None:
        self.settings = settings
        self.data_layer = data_layer
        self.search = search
        self.runner = runner
        self.retrieval = retrieval

    def validate_model(self, alias: str | None) -> ModelInfo:
        return self.runner.resolve_model("copywriting", alias)

    async def create_stream(
        self,
        principal: Principal,
        request: CopywritingRequest,
        trace_id: str | None,
        *,
        slot: GenerationSlot | None = None,
    ) -> tuple[str, AsyncIterator[str]]:
        model = self.validate_model(request.model)
        self.runner.require_llm()
        owned_slot = slot is None
        if slot is None:
            slot = await self.runner.acquire_slot(principal)
        query = " ".join(
            part for part in (request.purpose, request.style or "", request.audience or "") if part
        )

        async def prepare() -> PreparedGeneration:
            async def search_web() -> SearchOutcome:
                if not request.use_search:
                    return SearchOutcome(results=(), degraded=True)
                return await self.search.ainvoke(
                    SearchArgs(
                        query=query,
                        limit=self.settings.search_limit,
                        engines=self.settings.search_engine_list,
                    ),
                    scope=SearchScope(
                        tenant_id=principal.tenant_id,
                        user_id=principal.user_id,
                    ),
                )

            async def search_history() -> RetrievalResult:
                if not self.settings.retrieval_enabled or self.retrieval is None:
                    return RetrievalResult(hits=[], degraded=False)
                try:
                    return await asyncio.wait_for(
                        self.retrieval.search(
                            query,
                            tenant_id=principal.tenant_id,
                            user_id=principal.user_id,
                            entity_types=("research_report", "copywriting"),
                            top_k=self.settings.retrieval_top_k,
                            mode="hybrid",
                        ),
                        timeout=self.settings.retrieval_timeout_seconds,
                    )
                except Exception:
                    return RetrievalResult(hits=[], degraded=True)

            search_outcome, history_result = await asyncio.gather(
                search_web(),
                search_history(),
            )
            results = list(search_outcome.results)
            degraded = search_outcome.degraded or not results
            history_refs = [
                {
                    "title": hit.title,
                    "url": hit.url,
                    "snippet": hit.snippet,
                }
                for hit in history_result.hits
            ]
            citations = [{"title": result.title, "url": result.url} for result in results]
            for hit in history_result.hits:
                citations.append(
                    {
                        "title": hit.title,
                        "url": hit.url,
                        "snippet": hit.snippet,
                        "source": "history",
                        "entity": hit.entity_type,
                    }
                )

            return PreparedGeneration(
                messages=build_messages(
                    purpose=request.purpose,
                    style=request.style,
                    audience=request.audience,
                    platforms=request.platforms,
                    results=results,
                    degraded=degraded,
                    history=history_refs,
                ),
                citations=citations,
                degraded=degraded,
                retrieval_degraded=history_result.degraded,
                search_cache_hit=search_outcome.cache_hit,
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
            if owned_slot:
                await slot.release()
            raise
        return (
            str(task["id"]),
            self.runner.stream(spec, principal, model, task, slot, trace_id),
        )

    async def start(
        self,
        principal: Principal,
        request: CopywritingRequest,
        trace_id: str | None,
    ) -> AsyncIterator[str]:
        _, stream = await self.create_stream(principal, request, trace_id)
        return await prime_stream(stream)
