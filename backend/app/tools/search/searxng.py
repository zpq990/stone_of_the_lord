"""SearXNG JSON search client."""

from __future__ import annotations

from collections.abc import Sequence

import httpx

from app.tools.search.base import SearchResult, SearchUnavailable


class SearxngSearchProvider:
    def __init__(
        self,
        *,
        base_url: str,
        engines: Sequence[str],
        timeout_seconds: float,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.engines = tuple(engines)
        self.timeout_seconds = timeout_seconds

    async def search(
        self,
        query: str,
        *,
        limit: int,
        engines: Sequence[str] | None = None,
    ) -> list[SearchResult]:
        params: dict[str, str] = {"q": query, "format": "json"}
        selected = tuple(engines) if engines is not None else self.engines
        if selected:
            params["engines"] = ",".join(selected)
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(f"{self.base_url}/search", params=params)
                if response.status_code >= 400:
                    raise SearchUnavailable(f"SearXNG returned HTTP {response.status_code}")
                payload = response.json()
        except SearchUnavailable:
            raise
        except (httpx.TimeoutException, httpx.HTTPError, ValueError) as exc:
            raise SearchUnavailable(f"SearXNG request failed: {exc}") from exc

        results: list[SearchResult] = []
        for item in payload.get("results", []):
            url = str(item.get("url") or "")
            if not url:
                continue
            results.append(
                SearchResult(
                    title=str(item.get("title") or url),
                    url=url,
                    snippet=str(item.get("content") or item.get("snippet") or ""),
                )
            )
            if len(results) >= limit:
                break
        return results
