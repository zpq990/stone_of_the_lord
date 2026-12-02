"""Deterministic search providers for tests / local development."""

from __future__ import annotations

from collections.abc import Sequence

from app.tools.search.base import SearchResult


class MockSearchProvider:
    async def search(
        self,
        query: str,
        *,
        limit: int,
        engines: Sequence[str] | None = None,
    ) -> list[SearchResult]:
        results = [
            SearchResult(
                title=f"{query} - Mock Source A",
                url="https://example.com/a",
                snippet=f"关于 {query} 的示例摘要 A。",
            ),
            SearchResult(
                title=f"{query} - Mock Source B",
                url="https://example.com/b",
                snippet=f"关于 {query} 的示例摘要 B。",
            ),
        ]
        return results[:limit]


class NullSearchProvider:
    async def search(
        self,
        query: str,
        *,
        limit: int,
        engines: Sequence[str] | None = None,
    ) -> list[SearchResult]:
        return []
