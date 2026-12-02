"""Search provider protocol and shared types."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str


class SearchUnavailable(Exception):
    """Raised when the search backend cannot be reached or returns invalid data."""


class SearchProvider(Protocol):
    async def search(
        self,
        query: str,
        *,
        limit: int,
        engines: Sequence[str] | None = None,
    ) -> list[SearchResult]: ...
