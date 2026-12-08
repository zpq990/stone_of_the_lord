from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

from sqlalchemy import select

from app.agents.generation import GenerationRunner, generation_slot_key
from app.auth.models import AuditLog
from app.common import metrics
from app.common.errors import ServiceUnavailable, UpstreamError
from app.common.principal import Principal
from app.data_layer.models.generation import AgentTask
from app.llm.base import ChatMessage, ModelInfo
from app.llm.mock import MockLLMClient
from app.orchestration.breaker import BreakerState
from app.orchestration.pipeline import DispatchOutcome
from app.orchestration.schemas import DispatchRequest


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    event = None
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and event:
            frames.append((event, json.loads(line.split(":", 1)[1].strip())))
    return frames


def parse_sse_ids(text: str) -> list[tuple[str | None, str, dict[str, Any]]]:
    frames: list[tuple[str | None, str, dict[str, Any]]] = []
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


async def _headers(login, username: str) -> dict[str, str]:
    token = (await login(username))["accessToken"]
    return {"Authorization": f"Bearer {token}"}


async def _aggregate(env, headers: dict[str, str], **payload: Any):
    return await env.client.post(
        "/api/v1/gateway/dispatch",
        headers=headers,
        json={
            "input": "AI CRM 市场趋势，写一条朋友圈文案",
            "responseMode": "aggregate",
            "intents": ["research", "copywriting"],
            "payload": {"useSearch": False},
            **payload,
        },
    )


async def _gateway_audits(env) -> list[AuditLog]:
    async with env.session_factory() as session:
        return list(
            (await session.execute(select(AuditLog).where(AuditLog.action == "gateway.dispatch")))
            .scalars()
            .all()
        )


async def _tasks(env) -> list[AgentTask]:
    async with env.session_factory() as session:
        return list((await session.execute(select(AgentTask))).scalars().all())


class SecondCallFailsLLM(MockLLMClient):
    """One generation succeeds; the other fails at the provider."""

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        self.calls += 1
        if self.calls == 2:
            raise UpstreamError("mock upstream failure")
        async for token in super().stream_chat(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            yield token


async def test_aggregate_streams_two_agents_and_audits_once(
    env, create_user, login, serialized_data_layer
) -> None:
    user = await create_user("agg-stream")
    headers = await _headers(login, "agg-stream")
    requests = (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_requests_total",
            {
                "intent": "aggregate",
                "layer": "aggregate",
                "mode": "aggregate",
                "result": "ok",
            },
        )
        or 0.0
    )
    durations = (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_request_duration_seconds_count",
            {"intent": "aggregate", "mode": "aggregate"},
        )
        or 0.0
    )
    child_completed = (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_stream_terminal_total",
            {"intent": "research", "result": "completed"},
        )
        or 0.0
    )
    child_cancelled = (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_stream_terminal_total",
            {"intent": "research", "result": "cancelled"},
        )
        or 0.0
    )

    response = await _aggregate(env, headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")

    frames = parse_sse(response.text)
    events = [event for event, _ in frames]
    assert events[0] == "meta"
    assert events.count("done") == 1
    assert "error" not in events

    meta = frames[0][1]
    assert meta["mode"] == "aggregate"
    streams = {item["stream_id"]: item for item in meta["streams"]}
    assert set(streams) == {"research", "copywriting"}
    assert all(item["task_id"] for item in streams.values())

    token_streams = {payload["stream_id"] for event, payload in frames if event == "token"}
    assert token_streams == {"research", "copywriting"}

    stream_done = [payload for event, payload in frames if event == "stream_done"]
    assert len(stream_done) == 2
    result_by_stream = {payload["stream_id"]: payload["result_id"] for payload in stream_done}
    assert all(result_by_stream.values())

    done = frames[-1][1]
    assert done["status"] == "completed"
    assert {item["status"] for item in done["streams"]} == {"completed"}

    for task_id in (item["task_id"] for item in streams.values()):
        task = await env.client.get(f"/api/v1/tasks/{task_id}", headers=headers)
        assert task.status_code == 200, task.text
        assert task.json()["status"] == "completed"

    research = await env.client.get(
        f"/api/v1/agents/research/{result_by_stream['research']}", headers=headers
    )
    assert research.status_code == 200, research.text
    copywriting = await env.client.get(
        f"/api/v1/agents/copywriting/{result_by_stream['copywriting']}",
        headers=headers,
    )
    assert copywriting.status_code == 200, copywriting.text

    audits = await _gateway_audits(env)
    assert len(audits) == 1
    assert audits[0].meta["intent"] == "aggregate"
    assert audits[0].meta["mode"] == "aggregate"

    assert await env.redis.zcard(generation_slot_key(user.id)) == 0
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_requests_total",
            {
                "intent": "aggregate",
                "layer": "aggregate",
                "mode": "aggregate",
                "result": "ok",
            },
        )
        == requests + 1
    )
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_request_duration_seconds_count",
            {"intent": "aggregate", "mode": "aggregate"},
        )
        == durations + 1
    )
    # Child streams reached `done` before the relay closed them.
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_stream_terminal_total",
            {"intent": "research", "result": "completed"},
        )
        == child_completed + 1
    )
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_stream_terminal_total",
            {"intent": "research", "result": "cancelled"},
        )
        or 0.0
    ) == child_cancelled


async def test_aggregate_splits_input_per_intent(
    env, create_user, login, serialized_data_layer
) -> None:
    await create_user("agg-split")
    headers = await _headers(login, "agg-split")

    response = await _aggregate(
        env,
        headers,
        input="调研 AI CRM 趋势并写一条朋友圈文案",
    )
    assert response.status_code == 200, response.text

    frames = parse_sse(response.text)
    done = frames[-1][1]
    assert done["status"] == "completed"
    result_by_stream = {
        payload["stream_id"]: payload["result_id"]
        for event, payload in frames
        if event == "stream_done"
    }

    research = await env.client.get(
        f"/api/v1/agents/research/{result_by_stream['research']}", headers=headers
    )
    assert research.status_code == 200, research.text
    assert research.json()["topic"] == "调研 AI CRM 趋势"

    copywriting = await env.client.get(
        f"/api/v1/agents/copywriting/{result_by_stream['copywriting']}",
        headers=headers,
    )
    assert copywriting.status_code == 200, copywriting.text
    assert copywriting.json()["purpose"] == "AI CRM 趋势，写一条朋友圈文案"


async def test_aggregate_explicit_payload_wins_over_split(
    env, create_user, login, serialized_data_layer
) -> None:
    await create_user("agg-split-override")
    headers = await _headers(login, "agg-split-override")

    response = await _aggregate(
        env,
        headers,
        input="调研 AI CRM 趋势并写一条朋友圈文案",
        payload={
            "useSearch": False,
            "topic": "自定义调研主题",
            "purpose": "自定义文案用途",
        },
    )
    assert response.status_code == 200, response.text

    frames = parse_sse(response.text)
    result_by_stream = {
        payload["stream_id"]: payload["result_id"]
        for event, payload in frames
        if event == "stream_done"
    }

    research = await env.client.get(
        f"/api/v1/agents/research/{result_by_stream['research']}", headers=headers
    )
    assert research.status_code == 200, research.text
    assert research.json()["topic"] == "自定义调研主题"

    copywriting = await env.client.get(
        f"/api/v1/agents/copywriting/{result_by_stream['copywriting']}",
        headers=headers,
    )
    assert copywriting.status_code == 200, copywriting.text
    assert copywriting.json()["purpose"] == "自定义文案用途"


async def test_aggregate_falls_back_to_full_input_when_not_splittable(
    env, create_user, login, serialized_data_layer
) -> None:
    await create_user("agg-split-fallback")
    headers = await _headers(login, "agg-split-fallback")
    input_text = "AI CRM 趋势，写一条朋友圈文案"

    response = await _aggregate(env, headers, input=input_text)
    assert response.status_code == 200, response.text

    frames = parse_sse(response.text)
    result_by_stream = {
        payload["stream_id"]: payload["result_id"]
        for event, payload in frames
        if event == "stream_done"
    }

    research = await env.client.get(
        f"/api/v1/agents/research/{result_by_stream['research']}", headers=headers
    )
    assert research.status_code == 200, research.text
    assert research.json()["topic"] == input_text

    copywriting = await env.client.get(
        f"/api/v1/agents/copywriting/{result_by_stream['copywriting']}",
        headers=headers,
    )
    assert copywriting.status_code == 200, copywriting.text
    assert copywriting.json()["purpose"] == input_text


async def test_aggregate_partial_failure_keeps_successful_stream(
    env, create_user, login, serialized_data_layer
) -> None:
    await create_user("agg-partial")
    headers = await _headers(login, "agg-partial")
    runner: GenerationRunner = env.app.state.generation_runner
    runner.llm_client = SecondCallFailsLLM()

    response = await _aggregate(env, headers)
    assert response.status_code == 200, response.text
    frames = parse_sse(response.text)
    events = [event for event, _ in frames]

    assert "error" not in events
    assert len([event for event in events if event == "stream_done"]) == 1
    assert len([event for event in events if event == "stream_error"]) == 1
    assert events.count("done") == 1
    assert frames[-1][1]["status"] == "partial"

    done = frames[-1][1]
    statuses = {item["stream_id"]: item["status"] for item in done["streams"]}
    assert set(statuses.values()) == {"completed", "failed"}

    successful = next(item for item in done["streams"] if item["status"] == "completed")
    path = (
        f"/api/v1/agents/research/{successful['result_id']}"
        if successful["stream_id"] == "research"
        else f"/api/v1/agents/copywriting/{successful['result_id']}"
    )
    detail = await env.client.get(path, headers=headers)
    assert detail.status_code == 200, detail.text

    audits = await _gateway_audits(env)
    assert len(audits) == 1


async def test_aggregate_start_failure_returns_503_without_side_effects(
    env, create_user, login, monkeypatch
) -> None:
    user = await create_user("agg-start-fail")
    headers = await _headers(login, "agg-start-fail")
    runner: GenerationRunner = env.app.state.generation_runner

    async def fail(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise ServiceUnavailable("database down")

    monkeypatch.setattr(runner, "create_task", fail)

    response = await _aggregate(env, headers)
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "service_unavailable"
    assert await _tasks(env) == []
    assert await _gateway_audits(env) == []
    assert await env.redis.zcard(generation_slot_key(user.id)) == 0


async def test_aggregate_upstream_start_failure_records_breaker(
    env, create_user, login, monkeypatch
) -> None:
    await create_user("agg-start-upstream")
    headers = await _headers(login, "agg-start-upstream")
    runner: GenerationRunner = env.app.state.generation_runner
    breaker = env.app.state.gateway_pipeline.breaker_for("research")
    before = breaker.failures

    async def fail(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise UpstreamError("llm down")

    monkeypatch.setattr(runner, "create_task", fail)

    response = await _aggregate(env, headers)
    assert response.status_code == 502, response.text
    assert response.json()["code"] == "upstream_error"
    assert breaker.failures == before + 1


async def test_aggregate_partial_start_failure_streams_successful_child(
    env, create_user, login, monkeypatch, serialized_data_layer
) -> None:
    await create_user("agg-partial-start")
    headers = await _headers(login, "agg-partial-start")
    runner: GenerationRunner = env.app.state.generation_runner
    original = runner.create_task

    async def flaky(
        principal: Principal, spec: Any, model: Any, trace_id: str | None
    ) -> dict[str, Any]:
        if spec.intent == "copywriting":
            raise ServiceUnavailable("copywriting unavailable")
        return await original(principal, spec, model, trace_id)

    monkeypatch.setattr(runner, "create_task", flaky)

    response = await _aggregate(env, headers)
    assert response.status_code == 200, response.text
    frames = parse_sse(response.text)
    meta = {item["stream_id"]: item for item in frames[0][1]["streams"]}
    assert meta["research"]["status"] == "running"
    assert meta["copywriting"]["status"] == "failed"
    assert any(
        event == "stream_error" and payload["stream_id"] == "copywriting"
        for event, payload in frames
    )
    assert any(
        event == "stream_done" and payload["stream_id"] == "research" for event, payload in frames
    )
    assert frames[-1][1]["status"] == "partial"

    tasks = await _tasks(env)
    assert [task.type for task in tasks] == ["research"]
    assert len(await _gateway_audits(env)) == 1


async def test_aggregate_validates_intents(env, create_user, login) -> None:
    await create_user("agg-validation")
    headers = await _headers(login, "agg-validation")

    invalid_payloads = [
        {"intents": ["research"]},
        {"intents": ["research", "research"]},
        {"intents": ["research", "query"]},
        {"intents": ["research", "copywriting"], "intent": "research"},
    ]
    for payload in invalid_payloads:
        response = await env.client.post(
            "/api/v1/gateway/dispatch",
            headers=headers,
            json={
                "input": "调研并写文案",
                "responseMode": "aggregate",
                **payload,
            },
        )
        assert response.status_code == 400, response.text
        assert response.json()["code"] == "validation_error"

    response = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers=headers,
        json={
            "input": "调研并写文案",
            "intents": ["research", "copywriting"],
        },
    )
    assert response.status_code == 400, response.text
    assert await _tasks(env) == []
    assert await _gateway_audits(env) == []


async def test_aggregate_requires_both_scopes(env, create_user, login) -> None:
    await create_user("agg-scope")
    headers = await _headers(login, "agg-scope")
    created = await env.client.post(
        "/api/v1/apikeys",
        headers=headers,
        json={"name": "research-only", "scopes": ["research:rw"]},
    )
    assert created.status_code == 201, created.text
    api_key = created.json()["plaintext"]

    response = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers={"X-API-Key": api_key},
        json={
            "input": "调研并写文案",
            "responseMode": "aggregate",
            "intents": ["research", "copywriting"],
        },
    )
    assert response.status_code == 403, response.text
    assert response.json()["details"]["required"] == ["copywriting:rw"]
    assert await _tasks(env) == []
    assert await _gateway_audits(env) == []


async def test_aggregate_rejects_service_tokens(env) -> None:
    token, _ = await env.app.state.auth_service.issue_service_token("agg-service")
    response = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "input": "调研并写文案",
            "responseMode": "aggregate",
            "intents": ["research", "copywriting"],
        },
    )
    assert response.status_code == 403, response.text


async def test_aggregate_breaker_open_blocks_before_start(env, create_user, login) -> None:
    await create_user("agg-breaker")
    headers = await _headers(login, "agg-breaker")
    settings = env.app.state.settings
    breaker = env.app.state.gateway_pipeline.breaker_for("copywriting")
    rejected = (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_breaker_rejected_total", {"intent": "copywriting"}
        )
        or 0.0
    )
    for _ in range(settings.gateway_breaker_failure_threshold):
        await breaker.record_failure()
    assert breaker.state is BreakerState.OPEN

    response = await _aggregate(env, headers)
    assert response.status_code == 503, response.text
    assert response.json()["details"]["intent"] == "copywriting"
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_breaker_rejected_total", {"intent": "copywriting"}
        )
        == rejected + 1
    )
    assert await _tasks(env) == []
    assert await _gateway_audits(env) == []


async def test_aggregate_capacity_is_all_or_nothing(env, create_user, login) -> None:
    user = await create_user("agg-capacity")
    headers = await _headers(login, "agg-capacity")
    now = float((await env.redis.time())[0])
    await env.redis.zadd(generation_slot_key(user.id), {"seed-1": now + 60, "seed-2": now + 60})

    response = await _aggregate(env, headers)
    assert response.status_code == 429, response.text
    body = response.json()
    assert body["code"] == "rate_limited"
    assert body["details"] == {"required": 2, "active": 2, "limit": 2}
    assert await _tasks(env) == []
    assert await _gateway_audits(env) == []


async def test_aggregate_disconnect_keeps_children_running(
    env, create_user, login, serialized_data_layer
) -> None:
    user = await create_user("agg-disconnect")
    auth = {"Authorization": f"Bearer {(await login('agg-disconnect'))['accessToken']}"}
    principal = Principal(
        user_id=user.id,
        tenant_id=user.tenant_id,
        role=user.role,
        scopes=("research:rw", "copywriting:rw"),
    )
    runner: GenerationRunner = env.app.state.generation_runner
    runner.llm_client = MockLLMClient(delay_seconds=0.01)
    pipeline = env.app.state.gateway_pipeline
    audits: list[DispatchOutcome] = []

    async def on_complete(outcome: DispatchOutcome) -> None:
        audits.append(outcome)

    outcome = await pipeline.dispatch(
        DispatchRequest(
            input="AI CRM 市场趋势",
            response_mode="aggregate",
            intents=["research", "copywriting"],
            payload={"useSearch": False},
        ),
        principal,
        None,
        data_layer=env.app.state.data_layer,
        runner=runner,
        search=env.app.state.search_tool,
        retrieval=getattr(env.app.state, "retrieval", None),
        on_complete=on_complete,
    )
    assert outcome.stream is not None
    first = await anext(outcome.stream)
    first_frame = parse_sse(first)[0]
    assert first_frame[0] == "meta"
    aggregate_id = first_frame[1]["aggregate_id"]
    assert aggregate_id
    await outcome.stream.aclose()
    await runner.wait_idle()
    await pipeline.wait_background()

    assert len(audits) == 1
    assert audits[0].intent == "aggregate"

    tasks = await _tasks(env)
    assert {task.type for task in tasks} == {"research", "copywriting"}
    assert {task.status for task in tasks} == {"completed"}
    assert await env.redis.zcard(generation_slot_key(user.id)) == 0

    replay = await env.client.get(f"/api/v1/stream/aggregate/{aggregate_id}", headers=auth)
    assert replay.status_code == 200, replay.text
    frames = parse_sse_ids(replay.text)
    assert frames[0][1] == "meta"
    token_frames = [frame for frame in frames if frame[1] == "token"]
    assert len(token_frames) >= 2
    assert any(frame[1] == "stream_done" for frame in frames)
    assert frames[-1][1] == "done"
    assert all(frame[0] for frame in frames[1:])
