from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from uuid import UUID

import pytest
from sqlalchemy import select

from app.agents.generation import GenerationRunner, GenerationSpec
from app.agents.research.graph import DeepResearchGraph
from app.common import metrics
from app.common.errors import RateLimited, UpstreamError
from app.common.principal import Principal
from app.data_layer.models.generation import AgentTask
from app.data_layer.models.ops import EventLog
from app.llm.base import ChatMessage, ModelInfo, PreparedGeneration
from app.llm.mock import MockLLMClient


def parse_sse(text: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    event = None
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and event:
            frames.append((event, json.loads(line.split(":", 1)[1].strip())))
    return frames


def parse_sse_ids(text: str) -> list[tuple[str | None, str, dict]]:
    frames: list[tuple[str | None, str, dict]] = []
    event_id: str | None = None
    event: str | None = None
    data: str | None = None
    for line in [*text.splitlines(), ""]:
        if not line:
            if event is not None and data is not None:
                frames.append((event_id, event, json.loads(data)))
            event_id = None
            event = None
            data = None
        elif line.startswith("id:"):
            event_id = line.split(":", 1)[1].strip()
        elif line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data = line.split(":", 1)[1].strip()
    return frames


class FailingLLM:
    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        raise UpstreamError("mock upstream failure")
        yield ""  # pragma: no cover


async def test_research_sse_persists_and_lists(env, create_user, login):
    await create_user("sam")
    token = (await login("sam"))["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}

    response = await env.client.post(
        "/api/v1/agents/research",
        headers=headers,
        json={"topic": "2026 AI Agent 趋势"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")

    frames = parse_sse(response.text)
    events = [event for event, _ in frames]
    assert events[0] == "meta"
    assert "token" in events
    assert events[-1] == "done"
    done = frames[-1][1]
    assert done["task_id"]
    result_id = done["result_id"]

    fetched = await env.client.get(f"/api/v1/agents/research/{result_id}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["topic"] == "2026 AI Agent 趋势"
    assert "Mock" in body["contentMd"]
    assert body["citations"]

    listed = await env.client.get("/api/v1/agents/research", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == result_id

    async with env.session_factory() as session:
        task = await session.scalar(select(AgentTask).where(AgentTask.id == UUID(done["task_id"])))
        event_count = await session.scalar(
            select(EventLog).where(EventLog.event_type == "research_report.created")
        )
    assert task is not None and task.status == "completed"
    assert event_count is not None


async def test_research_deep_mode_streams_and_records_depth(env, create_user, login):
    await create_user("deep")
    token = (await login("deep"))["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}
    runs = sum(
        metrics.REGISTRY.get_sample_value("stone_research_deep_runs_total", {"result": result})
        or 0.0
        for result in ("ok", "degraded", "empty")
    )
    durations = sum(
        metrics.REGISTRY.get_sample_value(
            "stone_research_deep_duration_seconds_count", {"result": result}
        )
        or 0.0
        for result in (
            "ok",
            "degraded",
            "empty",
            "fallback_timeout",
            "fallback_error",
        )
    )
    rounds = metrics.REGISTRY.get_sample_value("stone_research_deep_rounds_count") or 0.0

    response = await env.client.post(
        "/api/v1/agents/research",
        headers=headers,
        json={"topic": "2026 AI Agent 趋势", "depth": "deep"},
    )
    assert response.status_code == 200, response.text

    frames = parse_sse(response.text)
    events = [event for event, _ in frames]
    assert events[0] == "meta"
    assert "token" in events
    assert events[-1] == "done"
    done = frames[-1][1]
    assert done["deep_fallback"] is None

    fetched = await env.client.get(f"/api/v1/agents/research/{done['result_id']}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["citations"]

    async with env.session_factory() as session:
        task = await session.scalar(select(AgentTask).where(AgentTask.id == UUID(done["task_id"])))
    assert task is not None and task.status == "completed"
    assert task.input["depth"] == "deep"
    assert (
        sum(
            metrics.REGISTRY.get_sample_value("stone_research_deep_runs_total", {"result": result})
            or 0.0
            for result in ("ok", "degraded", "empty")
        )
        == runs + 1
    )
    assert (
        sum(
            metrics.REGISTRY.get_sample_value(
                "stone_research_deep_duration_seconds_count", {"result": result}
            )
            or 0.0
            for result in (
                "ok",
                "degraded",
                "empty",
                "fallback_timeout",
                "fallback_error",
            )
        )
        == durations + 1
    )
    assert metrics.REGISTRY.get_sample_value("stone_research_deep_rounds_count") == rounds + 1


async def test_research_deep_requires_search(env, create_user, login):
    await create_user("deep-nosearch")
    token = (await login("deep-nosearch"))["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}

    response = await env.client.post(
        "/api/v1/agents/research",
        headers=headers,
        json={"topic": "2026 AI Agent 趋势", "depth": "deep", "useSearch": False},
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "deep_research_requires_search"


async def test_research_deep_disabled_returns_400(env, create_user, login, monkeypatch):
    await create_user("deep-disabled")
    token = (await login("deep-disabled"))["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}
    monkeypatch.setattr(env.app.state.settings, "research_deep_enabled", False)

    response = await env.client.post(
        "/api/v1/agents/research",
        headers=headers,
        json={"topic": "2026 AI Agent 趋势", "depth": "deep"},
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "deep_research_disabled"


async def test_research_deep_falls_back_when_graph_fails(env, create_user, login, monkeypatch):
    await create_user("deep-fallback")
    token = (await login("deep-fallback"))["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}

    async def boom(self, *args, **kwargs):
        raise RuntimeError("graph exploded")

    monkeypatch.setattr(DeepResearchGraph, "collect", boom)
    fallbacks = (
        metrics.REGISTRY.get_sample_value(
            "stone_research_deep_runs_total", {"result": "fallback_error"}
        )
        or 0.0
    )

    response = await env.client.post(
        "/api/v1/agents/research",
        headers=headers,
        json={"topic": "2026 AI Agent 趋势", "depth": "deep"},
    )
    assert response.status_code == 200, response.text
    frames = parse_sse(response.text)
    assert frames[0][0] == "meta"
    assert frames[-1][0] == "done"
    done = frames[-1][1]
    assert done["deep_fallback"] == "error"

    fetched = await env.client.get(f"/api/v1/agents/research/{done['result_id']}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert "Mock" in fetched.json()["contentMd"]
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_research_deep_runs_total", {"result": "fallback_error"}
        )
        == fallbacks + 1
    )


async def test_research_deep_timeout_falls_back(env, create_user, login, monkeypatch):
    await create_user("deep-timeout")
    token = (await login("deep-timeout"))["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}
    monkeypatch.setattr(env.app.state.settings, "research_deep_timeout_seconds", 0.05)

    async def slow(self, *args, **kwargs):
        await asyncio.sleep(5)

    monkeypatch.setattr(DeepResearchGraph, "collect", slow)
    fallbacks = (
        metrics.REGISTRY.get_sample_value(
            "stone_research_deep_runs_total", {"result": "fallback_timeout"}
        )
        or 0.0
    )

    response = await env.client.post(
        "/api/v1/agents/research",
        headers=headers,
        json={"topic": "2026 AI Agent 趋势", "depth": "deep"},
    )
    assert response.status_code == 200, response.text
    frames = parse_sse(response.text)
    assert frames[-1][0] == "done"
    done = frames[-1][1]
    assert done["deep_fallback"] == "timeout"

    fetched = await env.client.get(f"/api/v1/agents/research/{done['result_id']}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert "Mock" in fetched.json()["contentMd"]
    task = await env.client.get(f"/api/v1/tasks/{done['task_id']}", headers=headers)
    assert task.status_code == 200, task.text
    assert task.json()["result"]["deepFallback"] == "timeout"
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_research_deep_runs_total", {"result": "fallback_timeout"}
        )
        == fallbacks + 1
    )


async def test_copywriting_sse_persists(env, create_user, login):
    await create_user("tina")
    token = (await login("tina"))["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}

    response = await env.client.post(
        "/api/v1/agents/copywriting",
        headers=headers,
        json={
            "purpose": "朋友圈新品推广",
            "style": "轻松",
            "audience": "老客户",
            "platforms": ["朋友圈"],
        },
    )
    assert response.status_code == 200, response.text
    frames = parse_sse(response.text)
    assert next(event for event, _ in frames) == "meta"
    done = frames[-1][1]
    assert frames[-1][0] == "done"

    fetched = await env.client.get(
        f"/api/v1/agents/copywriting/{done['result_id']}", headers=headers
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["purpose"] == "朋友圈新品推广"


async def test_unknown_model_rejected_before_stream(env, create_user, login):
    await create_user("uma")
    token = (await login("uma"))["accessToken"]
    response = await env.client.post(
        "/api/v1/agents/research",
        headers={"Authorization": f"Bearer {token}"},
        json={"topic": "x", "model": "llm/not-exist"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "validation_error"


async def test_generation_error_frame_and_failed_task(env, create_user, login):
    await create_user("vera")
    token = (await login("vera"))["accessToken"]
    runner: GenerationRunner = env.app.state.generation_runner
    runner.llm_client = FailingLLM()

    response = await env.client.post(
        "/api/v1/agents/research",
        headers={"Authorization": f"Bearer {token}"},
        json={"topic": "失败测试"},
    )
    assert response.status_code == 200
    frames = parse_sse(response.text)
    assert frames[-1][0] == "error"
    assert frames[-1][1]["code"] == "upstream_error"

    async with env.session_factory() as session:
        tasks = list((await session.execute(select(AgentTask))).scalars())
    assert tasks and tasks[-1].status == "failed"

    listed = await env.client.get(
        "/api/v1/agents/research",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert listed.json()["items"] == []


async def test_generation_is_user_isolated(env, create_user, login):
    await create_user("wendy")
    await create_user("xavier")
    wendy_token = (await login("wendy"))["accessToken"]
    xavier_token = (await login("xavier"))["accessToken"]

    response = await env.client.post(
        "/api/v1/agents/research",
        headers={"Authorization": f"Bearer {wendy_token}"},
        json={"topic": "私有报告"},
    )
    done = parse_sse(response.text)[-1][1]

    hidden = await env.client.get(
        f"/api/v1/agents/research/{done['result_id']}",
        headers={"Authorization": f"Bearer {xavier_token}"},
    )
    assert hidden.status_code == 404


async def test_concurrency_limit(env, create_user):
    user = await create_user("yolanda")
    principal = Principal(
        user_id=user.id,
        tenant_id=user.tenant_id,
        role=user.role,
        scopes=("research:rw",),
    )
    runner: GenerationRunner = env.app.state.generation_runner
    slot1 = await runner.acquire_slot(principal)
    slot2 = await runner.acquire_slot(principal)
    with pytest.raises(RateLimited):
        await runner.acquire_slot(principal)
    await slot1.release()
    await slot2.release()


async def test_disconnect_continues_generation(env, create_user, login):
    user = await create_user("zoe")
    token = (await login("zoe"))["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}
    principal = Principal(
        user_id=user.id,
        tenant_id=user.tenant_id,
        role=user.role,
        scopes=("research:rw",),
    )
    runner: GenerationRunner = env.app.state.generation_runner
    runner.llm_client = MockLLMClient(delay_seconds=0.01)
    model = runner.resolve_model("research", None)

    async def prepare() -> PreparedGeneration:
        return PreparedGeneration(messages=[ChatMessage(role="user", content="x")])

    async def persist(text: str, prepared: PreparedGeneration) -> dict:
        return await env.app.state.data_layer.create(
            "research_report",
            principal.tenant_id,
            principal.user_id,
            {"title": "disconnect", "content_md": text},
            trace_id=None,
        )

    spec = GenerationSpec(
        intent="research", task_input={"topic": "disconnect"}, prepare=prepare, persist=persist
    )
    slot = await runner.acquire_slot(principal)
    task = await runner.create_task(principal, spec, model, None)
    stream = runner.stream(spec, principal, model, task, slot, None)
    first = await anext(stream)
    assert "meta" in first
    await stream.aclose()
    await runner.wait_idle()

    async with env.session_factory() as session:
        task_row = await session.get(AgentTask, UUID(task["id"]))
    assert task_row is not None and task_row.status == "completed"

    replay = await env.client.get(f"/api/v1/stream/{task['id']}", headers=headers)
    assert replay.status_code == 200, replay.text
    frames = parse_sse_ids(replay.text)
    assert frames[0][1] == "meta"
    assert frames[-1][1] == "done"
    token_frames = [frame for frame in frames if frame[1] == "token"]
    assert len(token_frames) >= 2
    assert all(frame[0] for frame in frames[1:])

    after_first_token = token_frames[0][0]
    assert after_first_token is not None
    resumed = await env.client.get(
        f"/api/v1/stream/{task['id']}",
        headers=headers,
        params={"after": after_first_token},
    )
    resumed_frames = parse_sse_ids(resumed.text)
    assert [frame[1] for frame in resumed_frames] == [
        "meta",
        *["token" for _ in token_frames[1:]],
        "done",
    ]
