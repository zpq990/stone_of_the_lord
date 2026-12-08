"""Search tool abstraction.

The protocol intentionally mirrors the shape of LangChain's ``BaseTool``
(``name`` / ``description`` / ``args_schema`` / async invoke) without taking a
LangChain dependency.  A thin ``BaseTool`` adapter can be added when LangGraph
lands; business code only depends on this protocol.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.common import metrics
from app.tools.search.base import SearchProvider, SearchResult, SearchUnavailable


@dataclass(frozen=True)
class SearchArgs:
    """Arguments visible to a (future) model-driven tool call."""

    query: str
    limit: int
    engines: tuple[str, ...] | None = None


@dataclass(frozen=True)
class SearchScope:
    """Runtime context; never exposed through ``args_schema``."""

    tenant_id: UUID
    user_id: UUID


@dataclass(frozen=True)
class SearchOutcome:
    results: tuple[SearchResult, ...] = ()
    degraded: bool = False
    error: str | None = None
    cache_hit: bool = False


class SearchTool(Protocol):
    name: str
    description: str
    args_schema: type[SearchArgs]

    async def ainvoke(self, args: SearchArgs, *, scope: SearchScope) -> SearchOutcome: ...


class ProviderSearchTool:
    """Adapt the existing provider protocol to the tool protocol."""

    name = "web_search"
    description = (
        "Search the public web and return up to `limit` results with title, URL and snippet."
    )
    args_schema = SearchArgs

    def __init__(self, provider: SearchProvider) -> None:
        self._provider = provider

    async def ainvoke(self, args: SearchArgs, *, scope: SearchScope) -> SearchOutcome:
        del scope  # Search results are public; the cache wrapper uses the scope.
        started = time.monotonic()
        try:
            results = await self._provider.search(
                args.query,
                limit=args.limit,
                engines=args.engines,
            )
        except SearchUnavailable:
            self._record("error", started)
            return SearchOutcome(degraded=True, error="search_unavailable")
        except Exception:
            self._record("error", started)
            raise
        self._record("empty" if not results else "ok", started)
        return SearchOutcome(results=tuple(results))

    @staticmethod
    def _record(result: str, started: float) -> None:
        metrics.SEARCH_UPSTREAM_REQUESTS.labels(result=result).inc()
        metrics.SEARCH_UPSTREAM_DURATION.observe(time.monotonic() - started)
