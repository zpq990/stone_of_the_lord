"""Per-user Redis cache for search tool results."""

from __future__ import annotations

import hashlib
import json
import logging
import unicodedata
from dataclasses import replace

from redis.asyncio import Redis

from app.common import metrics
from app.tools.search.base import SearchResult
from app.tools.search.tool import SearchArgs, SearchOutcome, SearchScope, SearchTool

logger = logging.getLogger(__name__)

CACHE_VERSION = 1


def normalize_query(query: str) -> str:
    """Normalize a query so whitespace/case variants share a cache entry."""
    normalized = unicodedata.normalize("NFKC", query)
    return " ".join(normalized.split()).casefold()


def build_cache_key(*, namespace: str, args: SearchArgs, scope: SearchScope) -> str:
    engines = ",".join(
        sorted(
            {
                unicodedata.normalize("NFKC", engine).strip().casefold()
                for engine in (args.engines or ())
                if engine.strip()
            }
        )
    )
    material = json.dumps(
        {
            "limit": args.limit,
            "engines": engines,
            "query": normalize_query(args.query),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return f"search:cache:v{CACHE_VERSION}:{namespace}:{scope.tenant_id}:{scope.user_id}:{digest}"


def _encode(outcome: SearchOutcome) -> str:
    return json.dumps(
        {
            "version": CACHE_VERSION,
            "results": [
                {
                    "title": result.title,
                    "url": result.url,
                    "snippet": result.snippet,
                }
                for result in outcome.results
            ],
            "degraded": outcome.degraded,
            "error": outcome.error,
        },
        ensure_ascii=False,
    )


def _decode(raw: str | bytes, *, limit: int) -> SearchOutcome | None:
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("version") != CACHE_VERSION:
        return None

    items = payload.get("results")
    if not isinstance(items, list):
        return None

    results: list[SearchResult] = []
    for item in items[: max(limit, 0)]:
        if not isinstance(item, dict):
            return None
        title = item.get("title")
        url = item.get("url")
        snippet = item.get("snippet")
        if (
            not isinstance(title, str)
            or not isinstance(url, str)
            or not isinstance(snippet, str)
            or not url
        ):
            return None
        results.append(SearchResult(title=title, url=url, snippet=snippet))

    degraded = payload.get("degraded")
    if not isinstance(degraded, bool):
        return None
    error = payload.get("error")
    if error is not None and not isinstance(error, str):
        return None
    return SearchOutcome(results=tuple(results), degraded=degraded, error=error)


class CachedSearchTool:
    """Read-through cache keyed by tenant/user, query, limit and engines."""

    def __init__(
        self,
        inner: SearchTool,
        redis: Redis,
        *,
        namespace: str,
        enabled: bool = True,
        ttl_seconds: int = 3600,
        empty_ttl_seconds: int = 300,
        error_ttl_seconds: int = 60,
    ) -> None:
        self.inner = inner
        self.redis = redis
        self.namespace = namespace
        self.enabled = enabled
        self.ttl_seconds = ttl_seconds
        self.empty_ttl_seconds = empty_ttl_seconds
        self.error_ttl_seconds = error_ttl_seconds
        self.name = inner.name
        self.description = inner.description
        self.args_schema = inner.args_schema

    async def ainvoke(self, args: SearchArgs, *, scope: SearchScope) -> SearchOutcome:
        if not self.enabled:
            metrics.SEARCH_CACHE_REQUESTS.labels(result="disabled").inc()
            return await self.inner.ainvoke(args, scope=scope)

        key = build_cache_key(namespace=self.namespace, args=args, scope=scope)
        cached = await self._read(key, limit=args.limit)
        if cached is not None:
            metrics.SEARCH_CACHE_REQUESTS.labels(result="hit").inc()
            return replace(cached, cache_hit=True)

        metrics.SEARCH_CACHE_REQUESTS.labels(result="miss").inc()
        outcome = await self.inner.ainvoke(args, scope=scope)
        await self._write(key, outcome)
        return outcome

    def _ttl(self, outcome: SearchOutcome) -> int:
        if outcome.degraded or outcome.error:
            return self.error_ttl_seconds
        if not outcome.results:
            return self.empty_ttl_seconds
        return self.ttl_seconds

    async def _read(self, key: str, *, limit: int) -> SearchOutcome | None:
        try:
            raw = await self.redis.get(key)
        except Exception:
            metrics.SEARCH_CACHE_ERRORS.labels(op="read").inc()
            logger.warning("search cache read failed", exc_info=True)
            return None
        if raw is None:
            return None
        outcome = _decode(raw, limit=limit)
        if outcome is None:
            metrics.SEARCH_CACHE_ERRORS.labels(op="decode").inc()
            logger.warning("search cache entry invalid; dropping it")
            await self._delete(key)
        return outcome

    async def _write(self, key: str, outcome: SearchOutcome) -> None:
        try:
            await self.redis.set(key, _encode(outcome), ex=self._ttl(outcome))
        except Exception:
            metrics.SEARCH_CACHE_ERRORS.labels(op="write").inc()
            logger.warning("search cache write failed", exc_info=True)

    async def _delete(self, key: str) -> None:
        try:
            await self.redis.delete(key)
        except Exception:
            metrics.SEARCH_CACHE_ERRORS.labels(op="delete").inc()
            logger.warning("search cache delete failed", exc_info=True)
