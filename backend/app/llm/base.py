"""LLM client protocol and shared types."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str

    def to_openai(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass(frozen=True)
class ModelInfo:
    alias: str
    provider: str
    model: str
    default_for: tuple[str, ...] = ()


@dataclass(frozen=True)
class PreparedGeneration:
    messages: list[ChatMessage]
    citations: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    degraded: bool = False
    retrieval_degraded: bool = False
    search_cache_hit: bool = False
    # Deep-research graph fallback reason ("timeout" | "error"), None if the
    # deep graph completed or the request used standard depth.
    deep_fallback: str | None = None


class LLMClient(Protocol):
    def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]: ...
