from __future__ import annotations

import httpx
import pytest
import respx

from app.tools.search.base import SearchUnavailable
from app.tools.search.mock import MockSearchProvider
from app.tools.search.searxng import SearxngSearchProvider


def _provider() -> SearxngSearchProvider:
    return SearxngSearchProvider(
        base_url="http://searx.test",
        engines=("google", "bing"),
        timeout_seconds=5,
    )


@respx.mock
async def test_searxng_parses_results():
    respx.get("http://searx.test/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {"title": "A", "url": "https://a.test", "content": "snippet a"},
                    {"title": "B", "url": "https://b.test", "content": "snippet b"},
                    {"title": "no-url"},
                ]
            },
        )
    )
    results = await _provider().search("query", limit=5)
    assert [result.url for result in results] == ["https://a.test", "https://b.test"]
    assert results[0].snippet == "snippet a"


@respx.mock
async def test_searxng_http_error_raises():
    respx.get("http://searx.test/search").mock(return_value=httpx.Response(500))
    with pytest.raises(SearchUnavailable):
        await _provider().search("query", limit=5)


@respx.mock
async def test_searxng_timeout_raises():
    respx.get("http://searx.test/search").mock(side_effect=httpx.ReadTimeout("timeout"))
    with pytest.raises(SearchUnavailable):
        await _provider().search("query", limit=5)


@respx.mock
async def test_searxng_respects_limit_and_engines_param():
    route = respx.get("http://searx.test/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {"title": "A", "url": "https://a.test"},
                    {"title": "B", "url": "https://b.test"},
                ]
            },
        )
    )
    results = await _provider().search("query", limit=1, engines=["duckduckgo"])
    assert len(results) == 1
    request = route.calls[0].request
    assert request.url.params["format"] == "json"
    assert request.url.params["engines"] == "duckduckgo"


async def test_mock_search_provider_returns_results():
    results = await MockSearchProvider().search("topic", limit=1)
    assert len(results) == 1
    assert results[0].url.startswith("https://")
