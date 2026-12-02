"""OpenCode Go client (Anthropic Messages API, https://opencode.ai/zen/go)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from uuid import uuid4

import httpx

from app.common.errors import UpstreamError, UpstreamTimeout
from app.core.config import Settings
from app.llm.base import ChatMessage, ModelInfo

ANTHROPIC_VERSION = "2023-06-01"


class OpenCodeClient:
    """Streams text deltas from the Anthropic-compatible OpenCode Go endpoint."""

    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.opencode_base_url.rstrip("/")
        self.api_key = settings.opencode_api_key
        self.timeout_seconds = settings.llm_timeout_seconds
        self.user_agent = f"{settings.app_name}/{settings.app_version}"

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key or "",
            "anthropic-version": ANTHROPIC_VERSION,
            "x-opencode-session": uuid4().hex,
            "User-Agent": self.user_agent,
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
        }

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        system_parts = [message.content for message in messages if message.role == "system"]
        payload: dict[str, object] = {
            "model": model.model,
            "max_tokens": max_tokens,
            "stream": True,
            "messages": [
                {"role": message.role, "content": message.content}
                for message in messages
                if message.role != "system"
            ],
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        if temperature is not None:
            payload["temperature"] = temperature

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/v1/messages",
                    headers=self._headers(),
                    json=payload,
                ) as response:
                    if response.status_code >= 400:
                        body = await response.aread()
                        raise UpstreamError(
                            f"opencode returned HTTP {response.status_code}",
                            details={
                                "provider": "opencode",
                                "status": response.status_code,
                                "body": body.decode("utf-8", errors="replace")[:500],
                            },
                        )
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[len("data:") :].strip()
                        if not data:
                            continue
                        try:
                            event = json.loads(data)
                        except json.JSONDecodeError:
                            continue

                        event_type = event.get("type")
                        if event_type == "message_stop":
                            break
                        if event_type == "error":
                            error = event.get("error") or {}
                            raise UpstreamError(
                                str(error.get("message") or "opencode stream error"),
                                details={"provider": "opencode", "error": error},
                            )
                        if event_type != "content_block_delta":
                            continue
                        delta = event.get("delta") or {}
                        if delta.get("type") == "text_delta":
                            text = delta.get("text")
                            if isinstance(text, str) and text:
                                yield text
        except httpx.TimeoutException as exc:
            raise UpstreamTimeout("opencode timed out", details={"provider": "opencode"}) from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(
                "opencode request failed",
                details={"provider": "opencode", "error": str(exc)},
            ) from exc
