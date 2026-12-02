from __future__ import annotations

import asyncio
from uuid import uuid4

from app.data_layer.models.generation import AgentTask
from tests.conftest import TestEnv as Env


async def _create_task(
    env: Env,
    user,
    *,
    status: str = "completed",
    result: dict | None = None,
) -> AgentTask:
    async with env.session_factory() as session:
        task = AgentTask(
            tenant_id=user.tenant_id,
            user_id=user.id,
            type="research",
            input={"topic": "test"},
            status=status,
            result=result,
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)
        return task


def _auth(login_result: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_result['accessToken']}"}


async def test_stream_completed_task_emits_meta_and_done(env, create_user, login):
    user = await create_user("stream_user")
    auth = _auth(await login("stream_user"))
    task = await _create_task(env, user, result={"resultId": "result-1"})

    response = await env.client.get(f"/api/v1/stream/{task.id}", headers=auth)

    assert response.status_code == 200, response.text
    body = response.text
    assert "event: meta" in body
    assert '"status":"completed"' in body
    assert "event: done" in body
    assert '"result_id":"result-1"' in body


async def test_stream_failed_task_emits_error(env, create_user, login):
    user = await create_user("stream_failed")
    auth = _auth(await login("stream_failed"))
    task = await _create_task(
        env,
        user,
        status="failed",
        result={"error": "upstream_error", "message": "boom"},
    )

    response = await env.client.get(f"/api/v1/stream/{task.id}", headers=auth)

    assert response.status_code == 200, response.text
    body = response.text
    assert "event: error" in body
    assert '"code":"upstream_error"' in body
    assert '"message":"boom"' in body


async def test_stream_running_task_transitions_to_done(env, create_user, login):
    user = await create_user("stream_running")
    auth = _auth(await login("stream_running"))
    task = await _create_task(env, user, status="running")

    async def finish() -> None:
        await asyncio.sleep(0.2)
        async with env.session_factory() as session:
            row = await session.get(AgentTask, task.id)
            assert row is not None
            row.status = "completed"
            row.result = {"resultId": "result-2"}
            await session.commit()

    finisher = asyncio.create_task(finish())
    response = await env.client.get(f"/api/v1/stream/{task.id}", headers=auth)
    await finisher

    assert response.status_code == 200, response.text
    body = response.text
    assert "event: meta" in body
    assert '"status":"running"' in body
    assert "event: done" in body
    assert '"result_id":"result-2"' in body


async def test_stream_missing_or_other_users_task_is_404(env, create_user, login):
    await create_user("stream_owner")
    await create_user("stream_other")
    auth = _auth(await login("stream_other"))

    missing = await env.client.get(f"/api/v1/stream/{uuid4()}", headers=auth)
    assert missing.status_code == 404

    owner = await create_user("stream_owner_2")
    task = await _create_task(env, owner, result={"resultId": "r"})
    other = await env.client.get(f"/api/v1/stream/{task.id}", headers=auth)
    assert other.status_code == 404
