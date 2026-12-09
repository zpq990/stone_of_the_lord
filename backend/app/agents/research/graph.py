"""LangGraph-based deep research preparation.

The graph only plans and gathers evidence.  Task ownership, SSE streaming,
retries, persistence and concurrency slots stay in ``GenerationRunner``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, TypedDict, cast

from langgraph.graph import END, START, StateGraph

from app.agents.research.prompts import build_plan_messages, build_reflect_messages
from app.common import metrics
from app.common.json_extract import extract_json_object
from app.core.config import Settings
from app.llm.base import ChatMessage, LLMClient, ModelInfo
from app.tools.search.base import SearchResult
from app.tools.search.tool import SearchArgs, SearchOutcome, SearchScope, SearchTool

logger = logging.getLogger(__name__)

_QUERY_MAX_CHARS = 200
_TEMPERATURE = 0.2


class DeepResearchState(TypedDict, total=False):
    queries: list[str]
    evidence: list[SearchResult]
    used_queries: list[str]
    rounds: int
    search_degraded: bool
    all_cached: bool


@dataclass(frozen=True)
class DeepResearchOutcome:
    results: tuple[SearchResult, ...]
    degraded: bool
    cache_hit: bool
    rounds: int
    # Set only when the deep graph did not complete and the caller fell back to
    # a standard search: "timeout" | "error".
    fallback: str | None = None


def _normalize_query(value: str) -> str:
    return " ".join(value.split())[:_QUERY_MAX_CHARS]


def _query_key(value: str) -> str:
    return _normalize_query(value).casefold()


def parse_queries(raw: str, *, max_queries: int) -> list[str]:
    """Parse ``{"queries": [...]}`` defensively, preserving first-seen order."""

    payload = extract_json_object(raw)
    if payload is None:
        return []
    raw_queries = payload.get("queries")
    if not isinstance(raw_queries, list):
        return []

    queries: list[str] = []
    seen: set[str] = set()
    for item in raw_queries:
        if not isinstance(item, str):
            continue
        query = _normalize_query(item)
        key = query.casefold()
        if not query or key in seen:
            continue
        seen.add(key)
        queries.append(query)
        if len(queries) >= max_queries:
            break
    return queries


class DeepResearchGraph:
    def __init__(self, *, settings: Settings, search: SearchTool, llm: LLMClient) -> None:
        self._settings = settings
        self._search = search
        self._llm = llm

    async def collect(
        self,
        topic: str,
        *,
        scope: SearchScope,
        model: ModelInfo,
    ) -> DeepResearchOutcome:
        max_queries = self._settings.research_deep_max_queries
        max_rounds = self._settings.research_deep_max_rounds
        max_results = self._settings.research_deep_max_results

        async def plan(state: DeepResearchState) -> dict[str, Any]:
            del state
            queries = await self._plan_queries(topic, model=model)
            if not queries:
                fallback = _normalize_query(topic)
                queries = [fallback] if fallback else []
            return {"queries": queries, "used_queries": []}

        async def search(state: DeepResearchState) -> dict[str, Any]:
            queries = list(state.get("queries") or [])
            evidence = list(state.get("evidence") or [])
            seen = {result.url.strip() for result in evidence if result.url.strip()}
            search_degraded = bool(state.get("search_degraded", False))
            all_cached = bool(state.get("all_cached", True)) and bool(queries)

            if queries:
                phase = "plan" if int(state.get("rounds", 0)) == 0 else "reflect"
                metrics.RESEARCH_DEEP_QUERIES.labels(phase=phase).inc(len(queries))
                outcomes = await asyncio.gather(
                    *(self._search_one(query, scope=scope) for query in queries)
                )
                for outcome in outcomes:
                    if outcome is None:
                        search_degraded = True
                        all_cached = False
                        continue
                    if outcome.degraded or outcome.error:
                        search_degraded = True
                    if not outcome.cache_hit:
                        all_cached = False
                    for result in outcome.results:
                        url = result.url.strip()
                        if not url or url in seen:
                            continue
                        seen.add(url)
                        if len(evidence) < max_results:
                            evidence.append(result)

            return {
                "queries": [],
                "evidence": evidence,
                "used_queries": [*(state.get("used_queries") or []), *queries],
                "rounds": int(state.get("rounds", 0)) + 1,
                "search_degraded": search_degraded,
                "all_cached": all_cached,
            }

        async def reflect(state: DeepResearchState) -> dict[str, Any]:
            evidence = list(state.get("evidence") or [])
            rounds = int(state.get("rounds", 0))
            if rounds >= max_rounds or len(evidence) >= max_results:
                return {"queries": []}
            if state.get("search_degraded", False) and not evidence:
                return {"queries": []}

            used = list(state.get("used_queries") or [])
            try:
                raw = await self._complete(
                    build_reflect_messages(
                        topic,
                        evidence,
                        used,
                        max_queries=max_queries,
                    ),
                    model=model,
                )
            except Exception:
                logger.warning("deep research reflection failed", exc_info=True)
                return {"queries": []}

            used_keys = {_query_key(query) for query in used}
            fresh = [
                query
                for query in parse_queries(raw, max_queries=max_queries)
                if _query_key(query) not in used_keys
            ]
            return {"queries": fresh[:max_queries]}

        def route(state: DeepResearchState) -> str:
            return "search" if state.get("queries") else "end"

        graph = StateGraph(DeepResearchState)
        graph.add_node("plan", plan)
        graph.add_node("search", search)
        graph.add_node("reflect", reflect)
        graph.add_edge(START, "plan")
        graph.add_edge("plan", "search")
        graph.add_edge("search", "reflect")
        graph.add_conditional_edges(
            "reflect",
            route,
            {"search": "search", "end": END},
        )
        compiled = graph.compile()

        raw = await compiled.ainvoke(
            {
                "queries": [],
                "evidence": [],
                "used_queries": [],
                "rounds": 0,
                "search_degraded": False,
                "all_cached": True,
            }
        )
        final = cast(DeepResearchState, raw)
        evidence = tuple(final.get("evidence") or [])
        degraded = bool(final.get("search_degraded", False)) or not evidence
        return DeepResearchOutcome(
            results=evidence,
            degraded=degraded,
            cache_hit=bool(evidence) and bool(final.get("all_cached", False)),
            rounds=int(final.get("rounds", 0)),
        )

    async def _plan_queries(self, topic: str, *, model: ModelInfo) -> list[str]:
        try:
            raw = await self._complete(
                build_plan_messages(
                    topic,
                    max_queries=self._settings.research_deep_max_queries,
                ),
                model=model,
            )
        except Exception:
            logger.warning("deep research planning failed", exc_info=True)
            return []
        return parse_queries(raw, max_queries=self._settings.research_deep_max_queries)

    async def _search_one(self, query: str, *, scope: SearchScope) -> SearchOutcome | None:
        try:
            return await self._search.ainvoke(
                SearchArgs(
                    query=query,
                    limit=self._settings.search_limit,
                    engines=self._settings.search_engine_list,
                ),
                scope=scope,
            )
        except Exception:
            logger.warning("deep research query failed", exc_info=True)
            return None

    async def _complete(self, messages: Sequence[ChatMessage], *, model: ModelInfo) -> str:
        parts: list[str] = []
        async for delta in self._llm.stream_chat(
            messages,
            model=model,
            temperature=_TEMPERATURE,
            max_tokens=self._settings.research_deep_llm_max_tokens,
        ):
            parts.append(delta)
        return "".join(parts).strip()


__all__ = ["DeepResearchGraph", "DeepResearchOutcome", "parse_queries"]
