from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select

from app.auth.models import AuditLog
from app.common import metrics
from app.orchestration.breaker import BreakerState


def _gateway_requests(intent: str, mode: str, result: str) -> float:
    return sum(
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_requests_total",
            {"intent": intent, "layer": layer, "mode": mode, "result": result},
        )
        or 0.0
        for layer in ("explicit", "rule", "llm", "fallback", "aggregate")
    )


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    event = None
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and event:
            frames.append((event, json.loads(line.split(":", 1)[1].strip())))
    return frames


async def _headers(login, username: str) -> dict[str, str]:
    token = (await login(username))["accessToken"]
    return {"Authorization": f"Bearer {token}"}


async def _dispatch(env, headers: dict[str, str], **payload: Any):
    return await env.client.post("/api/v1/gateway/dispatch", headers=headers, json=payload)


async def test_dispatch_research_stream_and_audit(env, create_user, login):
    await create_user("dispatch_stream")
    headers = await _headers(login, "dispatch_stream")
    requests = _gateway_requests("research", "stream", "ok")
    durations = (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_request_duration_seconds_count",
            {"intent": "research", "mode": "stream"},
        )
        or 0.0
    )
    terminals = (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_stream_terminal_total",
            {"intent": "research", "result": "completed"},
        )
        or 0.0
    )

    response = await _dispatch(env, headers, input="帮我调研 2026 AI Agent 趋势")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")

    frames = parse_sse(response.text)
    events = [event for event, _ in frames]
    assert events[0] == "meta"
    assert "token" in events
    assert events[-1] == "done"
    done = frames[-1][1]

    detail = await env.client.get(f"/api/v1/agents/research/{done['result_id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["topic"] == "帮我调研 2026 AI Agent 趋势"

    async with env.session_factory() as session:
        audits = list(
            (await session.execute(select(AuditLog).where(AuditLog.action == "gateway.dispatch")))
            .scalars()
            .all()
        )
    assert audits
    assert audits[-1].meta["intent"] == "research"
    assert audits[-1].meta["mode"] == "stream"
    assert _gateway_requests("research", "stream", "ok") == requests + 1
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_request_duration_seconds_count",
            {"intent": "research", "mode": "stream"},
        )
        == durations + 1
    )
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_stream_terminal_total",
            {"intent": "research", "result": "completed"},
        )
        == terminals + 1
    )
    assert (
        metrics.REGISTRY.get_sample_value("stone_sse_active_connections", {"kind": "gateway"})
        or 0.0
    ) == 0.0


async def test_dispatch_research_deep_passes_depth(env, create_user, login):
    await create_user("dispatch_deep")
    headers = await _headers(login, "dispatch_deep")

    response = await _dispatch(
        env,
        headers,
        input="帮我调研 2026 AI Agent 趋势",
        payload={"depth": "deep"},
    )
    assert response.status_code == 200, response.text
    frames = parse_sse(response.text)
    done = frames[-1][1]
    assert frames[-1][0] == "done"

    task = await env.client.get(f"/api/v1/tasks/{done['task_id']}", headers=headers)
    assert task.status_code == 200, task.text
    assert task.json()["input"]["depth"] == "deep"


async def test_dispatch_research_async_completes(env, create_user, login):
    await create_user("dispatch_async")
    headers = await _headers(login, "dispatch_async")

    response = await _dispatch(
        env,
        headers,
        input="帮我调研 2026 AI Agent 趋势",
        intent="research",
        responseMode="async",
    )
    assert response.status_code == 202, response.text
    body = response.json()
    task_id = body["taskId"]
    assert body["status"] == "running"
    assert body["statusUrl"] == f"/api/v1/tasks/{task_id}"
    assert body["streamUrl"] == f"/api/v1/stream/{task_id}"
    assert body["layer"] == "explicit"

    await env.app.state.gateway_pipeline.wait_background()
    await env.app.state.generation_runner.wait_idle()

    task = await env.client.get(f"/api/v1/tasks/{task_id}", headers=headers)
    assert task.status_code == 200, task.text
    payload = task.json()
    assert payload["status"] == "completed"
    result_id = payload["result"]["resultId"]

    detail = await env.client.get(f"/api/v1/agents/research/{result_id}", headers=headers)
    assert detail.status_code == 200, detail.text


async def test_dispatch_copywriting_stream(env, create_user, login):
    await create_user("dispatch_copy")
    headers = await _headers(login, "dispatch_copy")

    response = await _dispatch(
        env,
        headers,
        input="写一条朋友圈新品推广",
        intent="copywriting",
        payload={"style": "轻松", "audience": "老客户", "platforms": ["朋友圈"]},
    )
    assert response.status_code == 200, response.text
    frames = parse_sse(response.text)
    assert frames[0][0] == "meta"
    assert frames[-1][0] == "done"
    done = frames[-1][1]

    detail = await env.client.get(
        f"/api/v1/agents/copywriting/{done['result_id']}", headers=headers
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["purpose"] == "写一条朋友圈新品推广"


async def test_dispatch_query_returns_cards_scoped_to_user(env, create_user, login):
    await create_user("dispatch_query")
    await create_user("dispatch_query_other")
    headers = await _headers(login, "dispatch_query")
    other_headers = await _headers(login, "dispatch_query_other")

    created = await env.client.post(
        "/api/v1/agents/sales/cards",
        headers=headers,
        json={"name": "张三", "company": "某公司"},
    )
    assert created.status_code == 201, created.text

    response = await _dispatch(env, headers, input="张三", intent="query")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["intent"] == "query"
    assert body["layer"] == "explicit"
    assert body["agent"] == "data"
    assert body["result"]["cards"][0]["name"] == "张三"
    assert body["result"]["references"] == []

    other = await _dispatch(env, other_headers, input="张三", intent="query")
    assert other.status_code == 200, other.text
    assert other.json()["result"]["cards"] == []


async def test_dispatch_sales_returns_structured_links(env, create_user, login):
    await create_user("dispatch_sales")
    headers = await _headers(login, "dispatch_sales")

    response = await _dispatch(env, headers, input="帮我安排拜访客户", intent="sales")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "needs_structured_request"
    assert body["links"]["cards"]["path"] == "/api/v1/agents/sales/cards"
    assert body["links"]["cards"]["requiredScope"] == "sales:rw"


async def test_dispatch_general_is_unrouted(env, create_user, login):
    await create_user("dispatch_general")
    headers = await _headers(login, "dispatch_general")

    response = await _dispatch(env, headers, input="你好", intent="general")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unrouted"
    assert body["agent"] == "none"


async def test_dispatch_video_requires_materials(env, create_user, login):
    await create_user("dispatch_video")
    headers = await _headers(login, "dispatch_video")

    response = await _dispatch(env, headers, input="帮我剪个视频", intent="video")
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "validation_error"
    assert response.json()["details"]["reason"] == "no_image_materials"


async def test_dispatch_video_without_images_accepted(env, create_user, login):
    await create_user("dispatch_video_auto")
    headers = await _headers(login, "dispatch_video_auto")
    upload = await env.client.post(
        "/api/v1/files",
        headers=headers,
        files={"file": ("a.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
    )
    assert upload.status_code == 201, upload.text

    response = await _dispatch(env, headers, input="帮我剪个视频", intent="video")

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "queued"


async def test_dispatch_rejects_incompatible_mode(env, create_user, login):
    await create_user("dispatch_mode")
    headers = await _headers(login, "dispatch_mode")

    response = await _dispatch(
        env,
        headers,
        input="调研一下",
        intent="research",
        responseMode="sync",
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "validation_error"


async def test_dispatch_requires_scope(env, create_user, login):
    await create_user("dispatch_scope")
    headers = await _headers(login, "dispatch_scope")

    created = await env.client.post(
        "/api/v1/apikeys",
        headers=headers,
        json={"name": "sales-only", "scopes": ["sales:rw"]},
    )
    assert created.status_code == 201, created.text
    api_key = created.json()["plaintext"]

    response = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers={"X-API-Key": api_key},
        json={"input": "调研一下", "intent": "research"},
    )
    assert response.status_code == 403, response.text
    assert response.json()["details"]["required"] == ["research:rw"]


async def test_dispatch_requires_authentication(env):
    response = await env.client.post("/api/v1/gateway/dispatch", json={"input": "调研一下"})
    assert response.status_code == 401, response.text

    response = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers={"X-API-Key": "sk-invalid"},
        json={"input": "调研一下"},
    )
    assert response.status_code == 401, response.text


async def test_dispatch_breaker_open_returns_503(env, create_user, login):
    await create_user("dispatch_breaker")
    headers = await _headers(login, "dispatch_breaker")

    settings = env.app.state.settings
    breaker = env.app.state.gateway_pipeline.breaker_for("research")
    rejected = (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_breaker_rejected_total", {"intent": "research"}
        )
        or 0.0
    )
    errors = _gateway_requests("research", "stream", "error")
    for _ in range(settings.gateway_breaker_failure_threshold):
        await breaker.record_failure()
    assert breaker.state is BreakerState.OPEN
    assert (
        metrics.REGISTRY.get_sample_value("stone_gateway_breaker_state", {"intent": "research"})
        == 2.0
    )

    response = await _dispatch(env, headers, input="调研一下", intent="research")
    assert response.status_code == 503, response.text
    assert int(response.headers["retry-after"]) >= 1
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_gateway_breaker_rejected_total", {"intent": "research"}
        )
        == rejected + 1
    )
    assert _gateway_requests("research", "stream", "error") == errors + 1
