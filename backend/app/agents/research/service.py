"""Research agent service: search + history + retrieval + generation."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from app.agents.generation import (
    GenerationRunner,
    GenerationSlot,
    GenerationSpec,
    prime_stream,
)
from app.agents.research.graph import DeepResearchGraph, DeepResearchOutcome
from app.agents.research.prompts import build_messages
from app.agents.research.schemas import ResearchRequest
from app.common import metrics
from app.common.errors import ValidationError
from app.common.principal import Principal
from app.core.config import Settings
from app.data_layer.service import DataLayerService
from app.llm.base import ModelInfo, PreparedGeneration
from app.retrieval.service import RetrievalResult, RetrievalService
from app.tools.search.tool import SearchArgs, SearchOutcome, SearchScope, SearchTool

logger = logging.getLogger(__name__)


class ResearchService:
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
        return self.runner.resolve_model("research", alias)

    async def create_stream(
        self,
        principal: Principal,
        request: ResearchRequest,
        trace_id: str | None,
        *,
        slot: GenerationSlot | None = None,
    ) -> tuple[str, AsyncIterator[str]]:
        model = self.validate_model(request.model)
        llm = self.runner.require_llm()
        if request.depth == "deep":
            if not self.settings.research_deep_enabled:
                raise ValidationError(
                    "Deep research is disabled",
                    code="deep_research_disabled",
                    details={"reason": "deep_research_disabled"},
                )
            if not request.use_search:
                raise ValidationError(
                    "Deep research requires search",
                    code="deep_research_requires_search",
                    details={"reason": "deep_research_requires_search"},
                )
        owned_slot = slot is None
        if slot is None:
            slot = await self.runner.acquire_slot(principal)

        async def prepare() -> PreparedGeneration:
            scope = SearchScope(
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
            )

            async def search_web() -> SearchOutcome:
                if not request.use_search:
                    return SearchOutcome(results=(), degraded=True)
                return await self.search.ainvoke(
                    SearchArgs(
                        query=request.topic,
                        limit=self.settings.search_limit,
                        engines=self.settings.search_engine_list,
                    ),
                    scope=scope,
                )

            async def search_history() -> RetrievalResult:
                if not self.settings.retrieval_enabled or self.retrieval is None:
                    return RetrievalResult(hits=[], degraded=False)
                try:
                    return await asyncio.wait_for(
                        self.retrieval.search(
                            request.topic,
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

            async def collect_evidence() -> DeepResearchOutcome:
                fallback_reason: str | None = None
                if request.depth == "deep":
                    graph = DeepResearchGraph(
                        settings=self.settings,
                        search=self.search,
                        llm=llm,
                    )
                    started = time.monotonic()
                    try:
                        deep_outcome = await asyncio.wait_for(
                            graph.collect(request.topic, scope=scope, model=model),
                            timeout=self.settings.research_deep_timeout_seconds,
                        )
                    except TimeoutError:
                        fallback_reason = "timeout"
                        metrics.RESEARCH_DEEP_RUNS.labels(result="fallback_timeout").inc()
                        metrics.RESEARCH_DEEP_DURATION.labels(result="fallback_timeout").observe(
                            time.monotonic() - started
                        )
                        logger.warning("deep research timed out; falling back to standard search")
                    except Exception:
                        fallback_reason = "error"
                        metrics.RESEARCH_DEEP_RUNS.labels(result="fallback_error").inc()
                        metrics.RESEARCH_DEEP_DURATION.labels(result="fallback_error").observe(
                            time.monotonic() - started
                        )
                        logger.warning(
                            "deep research failed; falling back to standard search",
                            exc_info=True,
                        )
                    else:
                        result = (
                            "degraded"
                            if deep_outcome.degraded
                            else ("empty" if not deep_outcome.results else "ok")
                        )
                        metrics.RESEARCH_DEEP_RUNS.labels(result=result).inc()
                        metrics.RESEARCH_DEEP_DURATION.labels(result=result).observe(
                            time.monotonic() - started
                        )
                        metrics.RESEARCH_DEEP_ROUNDS.observe(deep_outcome.rounds)
                        return deep_outcome
                outcome = await search_web()
                return DeepResearchOutcome(
                    results=outcome.results,
                    degraded=outcome.degraded,
                    cache_hit=outcome.cache_hit,
                    rounds=0,
                    fallback=fallback_reason,
                )

            evidence, history_result = await asyncio.gather(
                collect_evidence(),
                search_history(),
            )
            results = list(evidence.results)
            degraded = evidence.degraded or not results
            history_refs = [
                {
                    "title": hit.title,
                    "url": hit.url,
                    "snippet": hit.snippet,
                }
                for hit in history_result.hits
            ]
            citations = [{"title": result.title, "url": result.url} for result in results]
            sources = [
                {
                    "title": result.title,
                    "url": result.url,
                    "snippet": result.snippet,
                }
                for result in results
            ]
            for hit in history_result.hits:
                reference = {
                    "title": hit.title,
                    "url": hit.url,
                    "snippet": hit.snippet,
                    "source": "history",
                    "entity": hit.entity_type,
                }
                citations.append(reference)
                sources.append(reference)

            return PreparedGeneration(
                messages=build_messages(
                    request.topic,
                    results,
                    degraded=degraded,
                    history=history_refs,
                ),
                citations=citations,
                sources=sources,
                degraded=degraded,
                retrieval_degraded=history_result.degraded,
                search_cache_hit=evidence.cache_hit,
                deep_fallback=evidence.fallback,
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
            task_input={"topic": request.topic, "depth": request.depth},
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
        request: ResearchRequest,
        trace_id: str | None,
    ) -> AsyncIterator[str]:
        _, stream = await self.create_stream(principal, request, trace_id)
        return await prime_stream(stream)
