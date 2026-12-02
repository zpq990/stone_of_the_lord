"""Embedding provider protocol and shared errors."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class EmbeddingUnavailable(RuntimeError):
    """Raised when the embedding model cannot be loaded or used."""


class EmbeddingProvider(Protocol):
    name: str
    dimension: int

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def warmup(self) -> None: ...
