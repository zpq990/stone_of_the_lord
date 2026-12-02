"""OpenAI-compatible streaming client shared by OpenCode and LiteLLM."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any

import httpx

from app.common.errors import UpstreamError, UpstreamTimeout
from app.llm.base import ChatMessage, ModelInfo


class OpenAICompatibleClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        timeout_seconds: float,
        provider_name: str,
        model_selector: Callable[[ModelInfo], str],
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.provider_name = provider_name
        self.model_selector = model_selector

    def _headers(self) -> dict[str, str]:
        if self.api_key:
            return {"Authorization": f"Bearer {self.api_key}"}
        return {}

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        payload: dict[str, Any] = {
            "model": self.model_selector(model),
            "messages": [message.to_openai() for message in messages],
            "stream": True,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        url = f"{self.base_url}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                async with client.stream(
                    "POST", url, headers=self._headers(), json=payload
                ) as response:
                    if response.status_code >= 400:
                        body = await response.aread()
                        raise UpstreamError(
                            f"{self.provider_name} returned HTTP {response.status_code}",
                            details={
                                "provider": self.provider_name,
                                "status": response.status_code,
                                "body": body.decode("utf-8", errors="replace")[:500],
                            },
                        )
                    async for line in response.aiter_lines():
                        token = _parse_sse_line(line)
                        if token is not None:
                            yield token
        except httpx.TimeoutException as exc:
            raise UpstreamTimeout(
                f"{self.provider_name} timed out", details={"provider": self.provider_name}
            ) from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(
                f"{self.provider_name} request failed",
                details={"provider": self.provider_name, "error": str(exc)},
            ) from exc


def _parse_sse_line(line: str) -> str | None:
    if not line.startswith("data:"):
        return None
    data = line[len("data:") :].strip()
    if not data or data == "[DONE]":
        return None
    try:
        chunk = json.loads(data)
    except json.JSONDecodeError:
        return None
    choices = chunk.get("choices") or []
    if not choices:
        return None
    delta = choices[0].get("delta") or {}
    content = delta.get("content")
    if isinstance(content, str) and content:
        return content
    return None
