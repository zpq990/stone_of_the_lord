from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest

from app.common import metrics
from app.tools.search.base import SearchResult, SearchUnavailable
from app.tools.search.cache import CachedSearchTool, build_cache_key
from app.tools.search.tool import ProviderSearchTool, SearchArgs, SearchScope

TENANT_ID = UUID(int=1)
USER_ID = UUID(int=2)
NAMESPACE = "test:mock"


class CountingProvider:
    def __init__(
        self,
        *,
        results: list[SearchResult] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.calls = 0
        self.results = (
            results
            if results is not None
            else [
                SearchResult(
                    title="Stone Agent",
                    url="https://example.com/stone",
                    snippet="Search result",
                )
            ]
        )
        self.error = error

    async def search(
        self,
        query: str,
        *,
        limit: int,
        engines: Sequence[str] | None = None,
    ) -> list[SearchResult]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.results[:limit]


class BrokenRedis:
    async def get(self, key: str) -> str | None:
        raise RuntimeError("redis unavailable")

    async def set(self, key: str, value: str, *, ex: int | None = None) -> None:
        raise RuntimeError("redis unavailable")

    async def delete(self, key: str) -> None:
        raise RuntimeError("redis unavailable")


@pytest.fixture
async def fake_redis():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        yield client
    finally:
        await client.aclose()


def make_scope(*, user_id: UUID = USER_ID, tenant_id: UUID = TENANT_ID) -> SearchScope:
    return SearchScope(tenant_id=tenant_id, user_id=user_id)


def make_args(
    *,
    query: str = "Stone Agent",
    limit: int = 5,
    engines: tuple[str, ...] | None = ("google", "bing"),
) -> SearchArgs:
    return SearchArgs(query=query, limit=limit, engines=engines)


def make_tool(
    fake_redis,
    provider: CountingProvider,
    **kwargs,
) -> CachedSearchTool:
    return CachedSearchTool(
        ProviderSearchTool(provider),
        fake_redis,
        namespace=NAMESPACE,
        **kwargs,
    )


async def test_cache_miss_then_hit_uses_success_ttl(fake_redis):
    provider = CountingProvider()
    tool = make_tool(fake_redis, provider)
    args = make_args()
    scope = make_scope()

    first = await tool.ainvoke(args, scope=scope)
    assert first.cache_hit is False
    assert first.degraded is False
    assert provider.calls == 1

    key = build_cache_key(namespace=NAMESPACE, args=args, scope=scope)
    assert await fake_redis.exists(key) == 1
    ttl = await fake_redis.ttl(key)
    assert 3500 < ttl <= 3600

    second = await tool.ainvoke(args, scope=scope)
    assert second.cache_hit is True
    assert second.results == first.results
    assert provider.calls == 1


async def test_cache_is_isolated_by_user_and_tenant(fake_redis):
    provider = CountingProvider()
    tool = make_tool(fake_redis, provider)
    args = make_args()

    await tool.ainvoke(args, scope=make_scope())
    await tool.ainvoke(args, scope=make_scope(user_id=uuid4()))
    await tool.ainvoke(args, scope=make_scope(tenant_id=uuid4()))
    assert provider.calls == 3

    base_key = build_cache_key(namespace=NAMESPACE, args=args, scope=make_scope())
    other_key = build_cache_key(
        namespace=NAMESPACE,
        args=args,
        scope=make_scope(user_id=uuid4()),
    )
    assert base_key != other_key


async def test_cache_key_normalizes_query_engines_and_limit(fake_redis):
    scope = make_scope()
    normalized = build_cache_key(
        namespace=NAMESPACE,
        args=make_args(query="Stone   Agent", engines=("google", "bing")),
        scope=scope,
    )
    reordered = build_cache_key(
        namespace=NAMESPACE,
        args=make_args(query=" stone agent ", engines=("bing", "Google")),
        scope=scope,
    )
    assert normalized == reordered
    assert "Stone" not in normalized
    assert "stone" not in normalized

    different_limit = build_cache_key(
        namespace=NAMESPACE,
        args=make_args(limit=3),
        scope=scope,
    )
    different_engines = build_cache_key(
        namespace=NAMESPACE,
        args=make_args(engines=("google",)),
        scope=scope,
    )
    assert normalized != different_limit
    assert normalized != different_engines


async def test_empty_results_use_empty_ttl(fake_redis):
    provider = CountingProvider(results=[])
    tool = make_tool(fake_redis, provider)
    args = make_args()
    scope = make_scope()

    outcome = await tool.ainvoke(args, scope=scope)
    assert outcome.results == ()
    assert outcome.degraded is False

    key = build_cache_key(namespace=NAMESPACE, args=args, scope=scope)
    ttl = await fake_redis.ttl(key)
    assert 0 < ttl <= 300

    cached = await tool.ainvoke(args, scope=scope)
    assert cached.cache_hit is True
    assert provider.calls == 1


async def test_provider_failure_is_cached_with_error_ttl(fake_redis):
    provider = CountingProvider(error=SearchUnavailable("down"))
    tool = make_tool(fake_redis, provider)
    args = make_args()
    scope = make_scope()

    outcome = await tool.ainvoke(args, scope=scope)
    assert outcome.degraded is True
    assert outcome.error == "search_unavailable"

    key = build_cache_key(namespace=NAMESPACE, args=args, scope=scope)
    ttl = await fake_redis.ttl(key)
    assert 0 < ttl <= 60

    cached = await tool.ainvoke(args, scope=scope)
    assert cached.degraded is True
    assert cached.cache_hit is True
    assert provider.calls == 1


async def test_corrupt_cache_entry_is_dropped_and_refetched(fake_redis):
    provider = CountingProvider()
    tool = make_tool(fake_redis, provider)
    args = make_args()
    scope = make_scope()
    key = build_cache_key(namespace=NAMESPACE, args=args, scope=scope)
    await fake_redis.set(key, "{not-json", ex=60)

    outcome = await tool.ainvoke(args, scope=scope)
    assert outcome.cache_hit is False
    assert provider.calls == 1

    raw = await fake_redis.get(key)
    assert raw is not None
    assert json.loads(raw)["version"] == 1


async def test_redis_failures_fail_open_without_logging_query(caplog):
    provider = CountingProvider()
    tool = CachedSearchTool(
        ProviderSearchTool(provider),
        BrokenRedis(),
        namespace=NAMESPACE,
    )
    args = make_args(query="very-secret-query")

    with caplog.at_level(logging.WARNING):
        outcome = await tool.ainvoke(args, scope=make_scope())

    assert outcome.cache_hit is False
    assert provider.calls == 1
    assert "very-secret-query" not in caplog.text


async def test_disabled_cache_calls_provider_every_time(fake_redis):
    provider = CountingProvider()
    tool = make_tool(fake_redis, provider, enabled=False)
    args = make_args()
    scope = make_scope()

    await tool.ainvoke(args, scope=scope)
    await tool.ainvoke(args, scope=scope)

    assert provider.calls == 2
    keys = [key async for key in fake_redis.scan_iter("search:cache:v1:*")]
    assert keys == []


def _sample(name: str, **labels: str) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


async def test_metrics_track_cache_hits_and_upstream_calls(fake_redis):
    provider = CountingProvider()
    tool = make_tool(fake_redis, provider)
    args = make_args()
    scope = make_scope()

    miss = _sample("stone_search_cache_requests_total", result="miss")
    hit = _sample("stone_search_cache_requests_total", result="hit")
    upstream = _sample("stone_search_upstream_requests_total", result="ok")
    durations = _sample("stone_search_upstream_duration_seconds_count")

    await tool.ainvoke(args, scope=scope)
    assert _sample("stone_search_cache_requests_total", result="miss") == miss + 1
    assert _sample("stone_search_upstream_requests_total", result="ok") == upstream + 1
    assert _sample("stone_search_upstream_duration_seconds_count") == durations + 1

    await tool.ainvoke(args, scope=scope)
    assert _sample("stone_search_cache_requests_total", result="hit") == hit + 1
    assert _sample("stone_search_upstream_requests_total", result="ok") == upstream + 1


async def test_metrics_track_disabled_cache_and_cache_errors(fake_redis):
    disabled = _sample("stone_search_cache_requests_total", result="disabled")
    disabled_tool = make_tool(fake_redis, CountingProvider(), enabled=False)
    await disabled_tool.ainvoke(make_args(), scope=make_scope())
    assert _sample("stone_search_cache_requests_total", result="disabled") == disabled + 1

    read_errors = _sample("stone_search_cache_errors_total", op="read")
    write_errors = _sample("stone_search_cache_errors_total", op="write")
    broken = CachedSearchTool(
        ProviderSearchTool(CountingProvider()),
        BrokenRedis(),  # type: ignore[arg-type]
        namespace=NAMESPACE,
    )
    await broken.ainvoke(make_args(), scope=make_scope())
    assert _sample("stone_search_cache_errors_total", op="read") == read_errors + 1
    assert _sample("stone_search_cache_errors_total", op="write") == write_errors + 1


async def test_metrics_track_decode_errors(fake_redis):
    provider = CountingProvider()
    tool = make_tool(fake_redis, provider)
    args = make_args()
    scope = make_scope()
    key = build_cache_key(namespace=NAMESPACE, args=args, scope=scope)
    await fake_redis.set(key, "{not-json", ex=60)
    decode_errors = _sample("stone_search_cache_errors_total", op="decode")

    await tool.ainvoke(args, scope=scope)

    assert _sample("stone_search_cache_errors_total", op="decode") == decode_errors + 1


async def test_metrics_track_upstream_failures_and_empty_results(fake_redis):
    failing = CachedSearchTool(
        ProviderSearchTool(CountingProvider(error=SearchUnavailable("down"))),
        fake_redis,
        namespace=NAMESPACE,
        ttl_seconds=3600,
        empty_ttl_seconds=300,
        error_ttl_seconds=1,
    )
    errors = _sample("stone_search_upstream_requests_total", result="error")
    await failing.ainvoke(make_args(query="failure"), scope=make_scope())
    assert _sample("stone_search_upstream_requests_total", result="error") == errors + 1

    empty = CachedSearchTool(
        ProviderSearchTool(CountingProvider(results=[])),
        fake_redis,
        namespace=NAMESPACE,
    )
    empties = _sample("stone_search_upstream_requests_total", result="empty")
    await empty.ainvoke(make_args(query="empty"), scope=make_scope())
    assert _sample("stone_search_upstream_requests_total", result="empty") == empties + 1
