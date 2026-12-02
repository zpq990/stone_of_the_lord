"""LiteLLM client (OpenAI-compatible gateway on port 9564)."""

from __future__ import annotations

from app.core.config import Settings
from app.llm.openai_compat import OpenAICompatibleClient


class LiteLLMClient(OpenAICompatibleClient):
    def __init__(self, settings: Settings) -> None:
        super().__init__(
            base_url=settings.litellm_base_url,
            api_key=settings.litellm_api_key,
            timeout_seconds=settings.llm_timeout_seconds,
            provider_name="litellm",
            model_selector=lambda model: model.alias,
        )
