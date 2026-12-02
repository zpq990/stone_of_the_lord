"""Embedding provider factory."""

from __future__ import annotations

from app.core.config import Settings
from app.embeddings.base import EmbeddingProvider
from app.embeddings.fastembed import FastEmbedProvider
from app.embeddings.hash import HashEmbeddingProvider


def build_embedding_provider(settings: Settings) -> EmbeddingProvider | None:
    if settings.embedding_provider == "none":
        return None
    if settings.embedding_provider == "hash":
        return HashEmbeddingProvider(settings.embedding_dimension)
    return FastEmbedProvider(
        model_name=settings.embedding_model,
        dimension=settings.embedding_dimension,
        cache_dir=settings.embedding_cache_dir,
    )
