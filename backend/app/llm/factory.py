"""LLM client factory."""

from __future__ import annotations

import logging

from app.core.config import Settings
from app.llm.base import LLMClient
from app.llm.litellm import LiteLLMClient
from app.llm.mock import MockLLMClient
from app.llm.opencode import OpenCodeClient
from app.llm.registry import ModelRegistry

logger = logging.getLogger(__name__)


def build_model_registry(settings: Settings) -> ModelRegistry:
    return ModelRegistry.from_yaml(
        settings.llm_providers_path,
        fallback_alias=settings.llm_default_model,
        fallback_provider=settings.llm_provider,
    )


def build_llm_client(settings: Settings) -> LLMClient | None:
    if settings.llm_provider == "mock":
        return MockLLMClient(delay_seconds=settings.llm_mock_delay_seconds)
    if settings.llm_provider == "litellm":
        return LiteLLMClient(settings)
    if not settings.opencode_api_key:
        logger.warning(
            "OPENCODE_API_KEY is missing; research/copywriting endpoints will return 503"
        )
        return None
    return OpenCodeClient(settings)
