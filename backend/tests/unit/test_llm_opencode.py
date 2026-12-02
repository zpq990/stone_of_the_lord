from __future__ import annotations

import json

import httpx
import pytest
import respx

from app.common.errors import UpstreamError, UpstreamTimeout
from app.core.config import Settings
from app.llm.base import ChatMessage, ModelInfo
from app.llm.opencode import OpenCodeClient

MODEL = ModelInfo(alias="llm/test", provider="opencode", model="test-model")
URL = "https://go.test/zen/go/v1/messages"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        opencode_api_key="sk-test",
        opencode_base_url="https://go.test/zen/go",
        llm_timeout_seconds=5,
    )


def _sse(*events: dict) -> str:
    return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)


def _delta(text: str, kind: str = "text_delta") -> dict:
    return {
        "type": "content_block_delta",
        "index": 1,
        "delta": {"type": kind, "text": text}
        if kind == "text_delta"
        else {"type": kind, "thinking": text},
    }


@respx.mock
async def test_stream_chat_parses_text_deltas_and_headers(settings):
    body = _sse(
        {"type": "message_start", "message": {"id": "m1"}},
        _delta("thinking ", kind="thinking_delta"),
        _delta("你"),
        _delta("好"),
        {"type": "message_stop"},
    )
    route = respx.post(URL).mock(
        return_value=httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    )
    client = OpenCodeClient(settings)
    tokens = [
        token
        async for token in client.stream_chat(
            [
                ChatMessage(role="system", content="system prompt"),
                ChatMessage(role="user", content="hi"),
            ],
            model=MODEL,
            temperature=0.1,
            max_tokens=16,
        )
    ]
    assert tokens == ["你", "好"]
    request = route.calls[0].request
    payload = json.loads(request.content)
    assert payload["model"] == "test-model"
    assert payload["stream"] is True
    assert payload["system"] == "system prompt"
    assert payload["messages"] == [{"role": "user", "content": "hi"}]
    assert request.headers["x-api-key"] == "sk-test"
    assert request.headers["anthropic-version"] == "2023-06-01"
    assert request.headers["x-opencode-session"]
    assert request.headers["User-Agent"].startswith("stone-agent/")


@respx.mock
async def test_stream_chat_http_error(settings):
    respx.post(URL).mock(return_value=httpx.Response(402, text='{"error":"no balance"}'))
    client = OpenCodeClient(settings)
    with pytest.raises(UpstreamError):
        _ = [
            token
            async for token in client.stream_chat(
                [ChatMessage(role="user", content="hi")],
                model=MODEL,
                temperature=0.1,
                max_tokens=16,
            )
        ]


@respx.mock
async def test_stream_chat_timeout(settings):
    respx.post(URL).mock(side_effect=httpx.ReadTimeout("timeout"))
    client = OpenCodeClient(settings)
    with pytest.raises(UpstreamTimeout):
        _ = [
            token
            async for token in client.stream_chat(
                [ChatMessage(role="user", content="hi")],
                model=MODEL,
                temperature=0.1,
                max_tokens=16,
            )
        ]


@respx.mock
async def test_stream_chat_ignores_non_text_deltas(settings):
    body = _sse(
        _delta("thinking", kind="thinking_delta"),
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
        {"type": "message_stop"},
    )
    respx.post(URL).mock(
        return_value=httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    )
    client = OpenCodeClient(settings)
    tokens = [
        token
        async for token in client.stream_chat(
            [ChatMessage(role="user", content="hi")],
            model=MODEL,
            temperature=0.1,
            max_tokens=16,
        )
    ]
    assert tokens == []
