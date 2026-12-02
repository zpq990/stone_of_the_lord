"""Local fastembed provider (ONNX, CPU)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.embeddings.base import EmbeddingUnavailable

logger = logging.getLogger(__name__)


class FastEmbedProvider:
    name = "fastembed"

    def __init__(
        self,
        *,
        model_name: str,
        dimension: int,
        cache_dir: Path,
    ) -> None:
        self.model_name = model_name
        self.dimension = dimension
        self.cache_dir = cache_dir
        self._model: Any | None = None
        self._lock = asyncio.Lock()

    def _load_sync(self) -> Any:
        try:
            from fastembed import TextEmbedding
        except Exception as exc:  # pragma: no cover - import failure
            raise EmbeddingUnavailable("fastembed is not installed") from exc

        supported = TextEmbedding.list_supported_models()
        entry = next(
            (item for item in supported if item.get("model") == self.model_name),
            None,
        )
        if entry is None:
            raise EmbeddingUnavailable(f"unsupported embedding model: {self.model_name}")
        model_dimension = int(entry.get("dim") or 0)
        if model_dimension != self.dimension:
            raise EmbeddingUnavailable(
                f"embedding dimension mismatch: model={model_dimension} config={self.dimension}"
            )

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            return TextEmbedding(
                model_name=self.model_name,
                cache_dir=str(self.cache_dir),
            )
        except Exception as exc:
            raise EmbeddingUnavailable("failed to load embedding model") from exc

    async def _ensure_model(self) -> Any:
        if self._model is not None:
            return self._model
        async with self._lock:
            if self._model is None:
                self._model = await asyncio.to_thread(self._load_sync)
        return self._model

    async def warmup(self) -> None:
        await self._ensure_model()

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        model = await self._ensure_model()
        if not texts:
            return []

        def _run() -> list[list[float]]:
            return [[float(value) for value in vector] for vector in model.embed(list(texts))]

        try:
            vectors = await asyncio.to_thread(_run)
        except Exception as exc:
            raise EmbeddingUnavailable("embedding failed") from exc

        for vector in vectors:
            if len(vector) != self.dimension:
                raise EmbeddingUnavailable(
                    f"embedding dimension mismatch: got {len(vector)}, expected {self.dimension}"
                )
        return vectors
