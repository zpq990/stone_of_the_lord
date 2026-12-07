from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from uuid import UUID, uuid4

from app.data_layer.models.generation import AgentTask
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


async def _create_task(
    env: Env,
    user,
    *,
    status: str = "running",
    result: dict | None = None,
) -> AgentTask:
    async with env.session_factory() as session:
        task = AgentTask(
            tenant_id=user.tenant_id,
            user_id=user.id,
            type="research",
            input={"topic": "stream", "model": "mock/model"},
            status=status,
            result=result,
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)
        return task


def _auth(login_result: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_result['accessToken']}"}


async def _seed(env: Env, task_id: UUID) -> tuple[str, str, str]:
    store = env.app.state.task_stream
    meta_id = await store.append(
        task_id,
        "meta",
        {"task_id": str(task_id), "model": "mock/model", "type": "research"},
        refresh_ttl=True,
    )
    first_token = await store.append(task_id, "token", {"delta": "你", "index": 0})
    second_token = await store.append(task_id, "token", {"delta": "好", "index": 1})
    await store.append(
        task_id,
        "done",
        {"task_id": str(task_id), "result_id": "result-1"},
        refresh_ttl=True,
    )
    return meta_id, first_token, second_token


async def test_replays_stored_token_stream(env, create_user, login):
    user = await create_user("replay_user")
    auth = _auth(await login("replay_user"))
    task = await _create_task(env, user, status="completed", result={"resultId": "result-1"})
    await _seed(env, task.id)

    response = await env.client.get(f"/api/v1/stream/{task.id}", headers=auth)

    assert response.status_code == 200, response.text
    frames = parse_frames(response.text)
    assert frames[0].event == "meta"
    assert frames[0].data["task_id"] == str(task.id)
    assert frames[0].data["model"] == "mock/model"
    assert [frame.event for frame in frames[1:]] == ["token", "token", "done"]
    assert [frame.data["delta"] for frame in frames[1:3]] == ["你", "好"]
    assert all(frame.event_id for frame in frames[1:])


async def test_cursor_and_last_event_id_resume(env, create_user, login):
    user = await create_user("replay_cursor")
    auth = _auth(await login("replay_cursor"))
    task = await _create_task(env, user, status="completed", result={"resultId": "result-1"})
    _, first_token, _ = await _seed(env, task.id)

    response = await env.client.get(
        f"/api/v1/stream/{task.id}",
        headers=auth,
        params={"after": first_token},
    )
    frames = parse_frames(response.text)
    assert [frame.event for frame in frames] == ["meta", "token", "done"]
    assert frames[1].data["delta"] == "好"

    # Header is equivalent when the query parameter is absent.
    response = await env.client.get(
        f"/api/v1/stream/{task.id}",
        headers={**auth, "Last-Event-ID": first_token},
    )
    frames = parse_frames(response.text)
    assert [frame.event for frame in frames] == ["meta", "token", "done"]
    assert frames[1].data["delta"] == "好"

    # Query wins over the header.
    response = await env.client.get(
        f"/api/v1/stream/{task.id}",
        headers={**auth, "Last-Event-ID": "0-0"},
        params={"after": first_token},
    )
    frames = parse_frames(response.text)
    assert [frame.event for frame in frames] == ["meta", "token", "done"]
    assert frames[1].data["delta"] == "好"


async def test_invalid_cursor_is_400_but_invalid_header_is_ignored(env, create_user, login):
    user = await create_user("replay_cursor_invalid")
    auth = _auth(await login("replay_cursor_invalid"))
    task = await _create_task(env, user, status="completed", result={"resultId": "result-1"})
    await _seed(env, task.id)

    bad = await env.client.get(
        f"/api/v1/stream/{task.id}",
        headers=auth,
        params={"after": "not-an-id"},
    )
    assert bad.status_code == 400
    assert bad.json()["code"] == "validation_error"

    ignored = await env.client.get(
        f"/api/v1/stream/{task.id}",
        headers={**auth, "Last-Event-ID": "not-an-id"},
    )
    assert ignored.status_code == 200
    assert parse_frames(ignored.text)[0].event == "meta"


async def test_other_user_cannot_replay(env, create_user, login):
    owner = await create_user("replay_owner")
    await create_user("replay_other")
    auth = _auth(await login("replay_other"))
    task = await _create_task(env, owner, status="completed", result={"resultId": "secret"})
    await _seed(env, task.id)

    response = await env.client.get(f"/api/v1/stream/{task.id}", headers=auth)

    assert response.status_code == 404
    assert "secret" not in response.text


async def test_stream_tails_events_written_by_another_worker(env, create_user, login):
    user = await create_user("replay_tail")
    auth = _auth(await login("replay_tail"))
    task = await _create_task(env, user)
    store = env.app.state.task_stream
    await store.append(task.id, "meta", {"task_id": str(task.id), "type": "research"})

    request_task = asyncio.create_task(env.client.get(f"/api/v1/stream/{task.id}", headers=auth))
    await asyncio.sleep(0.1)
    await store.append(task.id, "token", {"delta": "远", "index": 0})
    await store.append(task.id, "token", {"delta": "端", "index": 1})
    await store.append(
        task.id,
        "done",
        {"task_id": str(task.id), "result_id": "result-tail"},
    )
    response = await asyncio.wait_for(request_task, timeout=5.0)

    frames = parse_frames(response.text)
    assert [frame.event for frame in frames] == ["meta", "token", "token", "done"]
    assert "".join(frame.data.get("delta", "") for frame in frames) == "远端"


async def test_db_terminal_synthesizes_done_when_stream_has_no_terminal(env, create_user, login):
    user = await create_user("replay_terminal")
    auth = _auth(await login("replay_terminal"))
    task = await _create_task(env, user)
    store = env.app.state.task_stream
    await store.append(task.id, "meta", {"task_id": str(task.id), "type": "research"})
    await store.append(task.id, "token", {"delta": "片段", "index": 0})

    async with env.session_factory() as session:
        row = await session.get(AgentTask, task.id)
        assert row is not None
        row.status = "completed"
        row.result = {"resultId": "result-synth"}
        await session.commit()

    response = await env.client.get(f"/api/v1/stream/{task.id}", headers=auth)

    frames = parse_frames(response.text)
    assert [frame.event for frame in frames] == ["meta", "token", "done"]
    assert frames[-1].data["result_id"] == "result-synth"


async def test_store_read_failure_falls_back_to_status(env, create_user, login, monkeypatch):
    user = await create_user("replay_fallback")
    auth = _auth(await login("replay_fallback"))
    task = await _create_task(env, user, status="completed", result={"resultId": "result-fb"})
    await _seed(env, task.id)

    async def broken_read(*args, **kwargs):
        raise RuntimeError("redis down")

    monkeypatch.setattr(env.app.state.task_stream, "read", broken_read)

    response = await env.client.get(f"/api/v1/stream/{task.id}", headers=auth)

    assert response.status_code == 200
    frames = parse_frames(response.text)
    assert [frame.event for frame in frames] == ["meta", "done"]
    assert frames[-1].data["result_id"] == "result-fb"


async def test_unrelated_user_stream_is_not_visible(env, create_user, login):
    user = await create_user("replay_unrelated")
    auth = _auth(await login("replay_unrelated"))
    task = await _create_task(env, user, status="completed", result={"resultId": "mine"})
    other_id = uuid4()
    await env.app.state.task_stream.append(other_id, "token", {"delta": "other"})

    response = await env.client.get(f"/api/v1/stream/{task.id}", headers=auth)

    assert response.status_code == 200
    assert "other" not in response.text
