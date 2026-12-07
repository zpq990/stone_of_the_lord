"""Search provider factory (config/registry/search_sources.yaml + settings)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from redis.asyncio import Redis

from app.core.config import Settings
from app.tools.search.base import SearchProvider
from app.tools.search.cache import CachedSearchTool
from app.tools.search.mock import MockSearchProvider, NullSearchProvider
from app.tools.search.searxng import SearxngSearchProvider
from app.tools.search.tool import ProviderSearchTool, SearchTool


@dataclass(frozen=True)
class SearchConfig:
    base_url: str
    engines: tuple[str, ...]
    limit: int
    timeout_seconds: float


def load_search_config(path: Path, settings: Settings) -> SearchConfig:
    base_url = settings.searxng_base_url
    engines = settings.search_engine_list
    limit = settings.search_limit
    timeout_seconds = settings.search_timeout_seconds

    if path.is_file():
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        sources = raw.get("search_sources", [])
        source = next(
            (item for item in sources if item.get("id") == "searxng"),
            sources[0] if sources else None,
        )
        if source:
            base_url = str(source.get("base_url") or base_url)
            configured_engines = source.get("default_engines")
            if configured_engines:
                engines = tuple(str(engine) for engine in configured_engines)
        policy = raw.get("search_policy", {})
        limit = int(policy.get("max_results", limit))
        timeout_seconds = float(policy.get("timeout_seconds", timeout_seconds))

    return SearchConfig(
        base_url=base_url,
        engines=engines,
        limit=limit,
        timeout_seconds=timeout_seconds,
    )


def build_search_provider(settings: Settings) -> SearchProvider:
    if settings.search_provider == "none":
        return NullSearchProvider()
    if settings.search_provider == "mock":
        return MockSearchProvider()
    config = load_search_config(settings.search_sources_path, settings)
    return SearxngSearchProvider(
        base_url=config.base_url,
        engines=config.engines,
        timeout_seconds=config.timeout_seconds,
    )


def build_search_tool(
    settings: Settings,
    redis: Redis,
    *,
    provider: SearchProvider | None = None,
) -> SearchTool:
    resolved = provider or build_search_provider(settings)
    return CachedSearchTool(
        ProviderSearchTool(resolved),
        redis,
        namespace=f"{settings.env}:{settings.search_provider}",
        enabled=settings.search_cache_enabled,
        ttl_seconds=settings.search_cache_ttl_seconds,
        empty_ttl_seconds=settings.search_cache_empty_ttl_seconds,
        error_ttl_seconds=settings.search_cache_error_ttl_seconds,
    )
