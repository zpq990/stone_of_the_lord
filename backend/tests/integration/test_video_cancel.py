from __future__ import annotations

import asyncio
from typing import Any

from app.agents.generation import video_slot_key
from app.common import metrics
from tests.conftest import TestEnv as Env
from tests.fakes.video import FakeVideoRenderer

PNG = b"\x89PNG\r\n\x1a\nfake"


def _sample(name: str, **labels: str) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


def _headers(login_result: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_result['accessToken']}"}


async def _upload(env: Env, headers: dict[str, str]) -> str:
    response = await env.client.post(
        "/api/v1/files",
        headers=headers,
        files={"file": ("a.png", PNG, "image/png")},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _create_job(env: Env, headers: dict[str, str]) -> Any:
    image = await _upload(env, headers)
    return await env.client.post(
        "/api/v1/agents/video/jobs",
        headers=headers,
        json={"brief": "取消测试", "imageMaterialIds": [image]},
    )


async def _wait_for_render(renderer: FakeVideoRenderer) -> None:
    for _ in range(100):
        if renderer.last_spec is not None and renderer.progress_done.is_set():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("video render did not start")


async def _job_state(env: Env, headers: dict[str, str], job_id: str) -> dict:
    response = await env.client.get(f"/api/v1/agents/video/jobs/{job_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_cancel_video_job_stops_local_render(env, create_user, login, serialized_data_layer):
    user = await create_user("video-cancel-local")
    headers = _headers(await login("video-cancel-local"))
    renderer = FakeVideoRenderer(gate=asyncio.Event())
    env.app.state.video_job_runner.renderer = renderer
    env.app.state.video_renderer = renderer

    created = await _create_job(env, headers)
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait_for_render(renderer)
    local_before = _sample("stone_task_cancel_requests_total", type="video", result="local")
    confirmed_before = _sample(
        "stone_task_cancel_outcomes_total", type="video", outcome="confirmed"
    )
    conflict_before = _sample("stone_task_cancel_requests_total", type="video", result="conflict")

    cancelled = await env.client.post(
        f"/api/v1/agents/video/jobs/{body['jobId']}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text
    result = cancelled.json()
    assert result["status"] == "failed"
    assert result["error"] == "Video task cancelled"
    assert _sample("stone_task_cancel_requests_total", type="video", result="local") == (
        local_before + 1
    )
    assert (
        _sample("stone_task_cancel_outcomes_total", type="video", outcome="confirmed")
        == confirmed_before + 1
    )

    task = await env.client.get(f"/api/v1/tasks/{body['taskId']}", headers=headers)
    assert task.status_code == 200
    assert task.json()["status"] == "failed"
    assert task.json()["result"]["error"] == "cancelled"

    await env.app.state.video_job_runner.wait_idle()
    assert await env.redis.zcard(video_slot_key(user.id)) == 0

    again = await env.client.post(
        f"/api/v1/agents/video/jobs/{body['jobId']}/cancel", headers=headers
    )
    assert again.status_code == 409
    assert _sample("stone_task_cancel_requests_total", type="video", result="conflict") == (
        conflict_before + 1
    )


async def test_cancel_video_job_propagates_to_owner(env, create_user, login, serialized_data_layer):
    user = await create_user("video-cancel-remote")
    headers = _headers(await login("video-cancel-remote"))
    renderer = FakeVideoRenderer(gate=asyncio.Event())
    runner = env.app.state.video_job_runner
    runner.renderer = renderer
    env.app.state.video_renderer = renderer

    created = await _create_job(env, headers)
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait_for_render(renderer)

    # Simulate the job running on another worker: the local cancel map has no
    # entry, so only the Redis signal + owner watcher can stop the render.
    from uuid import UUID

    job_id = UUID(body["jobId"])
    runner._job_tasks.pop(job_id, None)
    runner._job_slots.pop(job_id, None)
    observed_before = _sample("stone_task_cancel_observed_total", type="video")
    signaled_before = _sample("stone_task_cancel_requests_total", type="video", result="signaled")

    cancelled = await env.client.post(
        f"/api/v1/agents/video/jobs/{body['jobId']}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "failed"
    assert cancelled.json()["error"] == "Video task cancelled"

    await runner.wait_idle()
    assert await env.redis.zcard(video_slot_key(user.id)) == 0
    assert _sample("stone_task_cancel_observed_total", type="video") == observed_before + 1
    assert _sample("stone_task_cancel_requests_total", type="video", result="signaled") == (
        signaled_before + 1
    )


async def test_cancel_video_job_requires_owner(env, create_user, login, serialized_data_layer):
    await create_user("video-cancel-owner")
    await create_user("video-cancel-other")
    owner_headers = _headers(await login("video-cancel-owner"))
    other_headers = _headers(await login("video-cancel-other"))
    renderer = FakeVideoRenderer(gate=asyncio.Event())
    runner = env.app.state.video_job_runner
    runner.renderer = renderer
    env.app.state.video_renderer = renderer

    created = await _create_job(env, owner_headers)
    body = created.json()
    await _wait_for_render(renderer)

    hidden = await env.client.post(
        f"/api/v1/agents/video/jobs/{body['jobId']}/cancel", headers=other_headers
    )
    assert hidden.status_code == 404

    cancelled = await env.client.post(
        f"/api/v1/agents/video/jobs/{body['jobId']}/cancel", headers=owner_headers
    )
    assert cancelled.status_code == 200
    await runner.wait_idle()
