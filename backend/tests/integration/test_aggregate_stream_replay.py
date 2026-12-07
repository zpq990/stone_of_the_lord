from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from uuid import uuid4

from app.common.aggregate_stream import AggregateStreamRegistry
from tests.conftest import TestEnv as Env


@dataclass(frozen=True)
class Frame:
    event: str
    data: dict
    event_id: str | None


def parse_frames(body: str) -> list[Frame]:
    frames: list[Frame] = []
    event_id: str | None = None
    event: str | None = None
    data: str | None = None
    for line in body.splitlines():
        if not line:
            if event is not None and data is not None:
                frames.append(Frame(event, json.loads(data), event_id))
            event_id = None
            event = None
            data = None
        elif line.startswith("id:"):
            event_id = line.split(":", 1)[1].strip()
        elif line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data = line.split(":", 1)[1].strip()
    if event is not None and data is not None:
        frames.append(Frame(event, json.loads(data), event_id))
    return frames


def _auth(login_result: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_result['accessToken']}"}


async def _aggregate(env: Env, auth: dict[str, str]):
    return await env.client.post(
        "/api/v1/gateway/dispatch",
        headers=auth,
        json={
            "input": "AI CRM 市场趋势，写一条朋友圈文案",
            "responseMode": "aggregate",
            "intents": ["research", "copywriting"],
            "payload": {"useSearch": False},
        },
    )


async def _register(
    env: Env,
    *,
    tenant_id,
    user_id,
) -> str:
    aggregate_id = str(uuid4())
    registry = AggregateStreamRegistry(
        env.app.state.task_stream.redis,
        ttl_seconds=env.app.state.task_stream.ttl_seconds,
    )
    await registry.register(
        aggregate_id,
        tenant_id=tenant_id,
        user_id=user_id,
        intents=["research", "copywriting"],
        meta={
            "mode": "aggregate",
            "aggregate_id": aggregate_id,
            "streams": [
                {"stream_id": "research", "agent": "research", "status": "running"},
                {"stream_id": "copywriting", "agent": "copywriting", "status": "running"},
            ],
        },
    )
    return aggregate_id


async def test_aggregate_frames_have_ids_and_replay(
    env, create_user, login, serialized_data_layer
) -> None:
    await create_user("agg-replay")
    auth = _auth(await login("agg-replay"))

    response = await _aggregate(env, auth)
    assert response.status_code == 200, response.text
    frames = parse_frames(response.text)
    assert frames[0].event == "meta"
    aggregate_id = frames[0].data["aggregate_id"]
    assert aggregate_id
    assert all(frame.event_id for frame in frames if frame.event != "ping")

    replay = await env.client.get(f"/api/v1/stream/aggregate/{aggregate_id}", headers=auth)
    assert replay.status_code == 200, replay.text
    replayed = parse_frames(replay.text)
    assert replayed[0].event == "meta"
    assert replayed[0].data["aggregate_id"] == aggregate_id
    assert [frame.event for frame in replayed[1:]] == [
        frame.event for frame in frames[1:] if frame.event != "ping"
    ]
    assert all(frame.event_id for frame in replayed[1:])

    tokens = [frame for frame in replayed if frame.event == "token"]
    assert len(tokens) >= 2
    cursor = tokens[0].event_id
    assert cursor is not None
    resumed = await env.client.get(
        f"/api/v1/stream/aggregate/{aggregate_id}",
        headers=auth,
        params={"after": cursor},
    )
    resumed_frames = parse_frames(resumed.text)
    assert resumed_frames[0].event == "meta"
    # Explicitly: the cursor skips the first token and nothing else.
    expected = [
        (frame.event, frame.data)
        for frame in replayed[1:]
        if not (frame.event == "token" and frame.event_id == cursor)
    ]
    assert [(frame.event, frame.data) for frame in resumed_frames[1:]] == expected


async def test_aggregate_replay_requires_owner_and_valid_cursor(
    env, create_user, login, serialized_data_layer
) -> None:
    await create_user("agg-replay-owner")
    await create_user("agg-replay-other")
    auth = _auth(await login("agg-replay-owner"))
    other_auth = _auth(await login("agg-replay-other"))

    response = await _aggregate(env, auth)
    aggregate_id = parse_frames(response.text)[0].data["aggregate_id"]

    hidden = await env.client.get(f"/api/v1/stream/aggregate/{aggregate_id}", headers=other_auth)
    assert hidden.status_code == 404
    assert hidden.json()["code"] == "not_found"

    missing = await env.client.get(f"/api/v1/stream/aggregate/{uuid4()}", headers=auth)
    assert missing.status_code == 404

    bad = await env.client.get(
        f"/api/v1/stream/aggregate/{aggregate_id}",
        headers=auth,
        params={"after": "not-a-cursor"},
    )
    assert bad.status_code == 400
    assert bad.json()["code"] == "validation_error"


async def test_aggregate_replay_tails_events_from_another_writer(env, create_user, login) -> None:
    user = await create_user("agg-replay-tail")
    auth = _auth(await login("agg-replay-tail"))
    aggregate_id = await _register(env, tenant_id=user.tenant_id, user_id=user.id)
    store = env.app.state.task_stream
    await store.append(
        aggregate_id,
        "meta",
        {"mode": "aggregate", "aggregate_id": aggregate_id, "streams": []},
    )
    await store.append(aggregate_id, "token", {"stream_id": "research", "delta": "远"})

    request_task = asyncio.create_task(
        env.client.get(f"/api/v1/stream/aggregate/{aggregate_id}", headers=auth)
    )
    await asyncio.sleep(0.1)
    await store.append(aggregate_id, "token", {"stream_id": "research", "delta": "端"})
    await store.append(
        aggregate_id,
        "done",
        {"mode": "aggregate", "status": "completed", "streams": []},
    )
    response = await asyncio.wait_for(request_task, timeout=5.0)

    frames = parse_frames(response.text)
    assert [frame.event for frame in frames] == ["meta", "token", "token", "done"]
    assert (
        "".join(frame.data.get("delta", "") for frame in frames if frame.event == "token") == "远端"
    )


async def test_aggregate_replay_synthesizes_terminal_from_registry(env, create_user, login) -> None:
    user = await create_user("agg-replay-terminal")
    auth = _auth(await login("agg-replay-terminal"))
    aggregate_id = await _register(env, tenant_id=user.tenant_id, user_id=user.id)
    store = env.app.state.task_stream
    await store.append(
        aggregate_id,
        "meta",
        {"mode": "aggregate", "aggregate_id": aggregate_id, "streams": []},
    )
    await store.append(aggregate_id, "token", {"stream_id": "research", "delta": "片段"})
    registry = AggregateStreamRegistry(store.redis, ttl_seconds=store.ttl_seconds)
    await registry.mark_terminal(
        aggregate_id,
        "done",
        {"mode": "aggregate", "status": "completed", "streams": []},
    )

    response = await env.client.get(f"/api/v1/stream/aggregate/{aggregate_id}", headers=auth)

    frames = parse_frames(response.text)
    assert [frame.event for frame in frames] == ["meta", "token", "done"]
    assert frames[-1].data["status"] == "completed"


async def test_aggregate_replay_404_after_registry_expires(env, create_user, login) -> None:
    user = await create_user("agg-replay-expired")
    auth = _auth(await login("agg-replay-expired"))
    aggregate_id = await _register(env, tenant_id=user.tenant_id, user_id=user.id)
    await env.app.state.task_stream.append(aggregate_id, "token", {"delta": "x"})
    await env.redis.delete(AggregateStreamRegistry.key(aggregate_id))

    response = await env.client.get(f"/api/v1/stream/aggregate/{aggregate_id}", headers=auth)

    assert response.status_code == 404
