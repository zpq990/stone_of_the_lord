from __future__ import annotations

import json
from collections.abc import Sequence

from app.tools.search.base import SearchResult
from app.tools.search.cache import CachedSearchTool
from app.tools.search.tool import ProviderSearchTool


def parse_sse(text: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    event = None
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and event:
            frames.append((event, json.loads(line.split(":", 1)[1].strip())))
    return frames


def done_payload(text: str) -> dict:
    frames = parse_sse(text)
    assert frames[-1][0] == "done", text
    return frames[-1][1]


class CountingProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def search(
        self,
        query: str,
        *,
        limit: int,
        engines: Sequence[str] | None = None,
    ) -> list[SearchResult]:
        self.calls += 1
        return [
            SearchResult(
                title=f"{query} - cached source",
                url="https://example.com/cached",
                snippet=f"关于 {query} 的缓存测试结果。",
            )
        ][:limit]


async def _research(env, headers: dict[str, str], topic: str, **extra) -> dict:
    response = await env.client.post(
        "/api/v1/agents/research",
        headers=headers,
        json={"topic": topic, **extra},
    )
    assert response.status_code == 200, response.text
    return done_payload(response.text)


async def test_research_search_cache_hit_and_user_isolation(env, create_user, login):
    provider = CountingProvider()
    env.app.state.search_tool = CachedSearchTool(
        ProviderSearchTool(provider),
        env.redis,
        namespace="test:cache",
    )

    await create_user("cache-a")
    await create_user("cache-b")
    headers_a = {"Authorization": f"Bearer {(await login('cache-a'))['accessToken']}"}
    headers_b = {"Authorization": f"Bearer {(await login('cache-b'))['accessToken']}"}
    topic = "2026 搜索缓存测试"

    first = await _research(env, headers_a, topic)
    assert first["search_cache_hit"] is False
    assert provider.calls == 1

    second = await _research(env, headers_a, topic)
    assert second["search_cache_hit"] is True
    assert provider.calls == 1

    third = await _research(env, headers_b, topic)
    assert third["search_cache_hit"] is False
    assert provider.calls == 2

    keys = [key async for key in env.redis.scan_iter("search:cache:v1:*")]
    assert len(keys) == 2
    assert topic not in "\n".join(keys)


async def test_disabled_search_does_not_write_cache(env, create_user, login):
    await create_user("cache-off")
    headers = {"Authorization": f"Bearer {(await login('cache-off'))['accessToken']}"}

    before = [key async for key in env.redis.scan_iter("search:cache:v1:*")]
    done = await _research(env, headers, "2026 不搜索缓存测试", useSearch=False)

    assert done["search_degraded"] is True
    assert done["search_cache_hit"] is False
    after = [key async for key in env.redis.scan_iter("search:cache:v1:*")]
    assert after == before
