"""Deterministic LLM used by tests and for key-less local development."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence

from app.llm.base import ChatMessage, ModelInfo

DEFAULT_TOKENS = (
    "# Mock 输出\n\n",
    "这是 ",
    "Mock ",
    "生成的",
    "内容",
    "，",
    "用于本地",
    "验证",
    "。",
)


class MockLLMClient:
    def __init__(self, tokens: Sequence[str] = DEFAULT_TOKENS, delay_seconds: float = 0.0) -> None:
        self.tokens = tuple(tokens)
        self.delay_seconds = delay_seconds

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        for token in self.tokens:
            if self.delay_seconds:
                await asyncio.sleep(self.delay_seconds)
            yield token
