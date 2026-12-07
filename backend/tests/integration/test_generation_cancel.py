from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from uuid import uuid4

from app.agents.generation import GenerationRunner, GenerationSpec
from app.common import metrics
from app.common.cancellation import CancellationStore
from app.common.principal import Principal
from app.data_layer.models.generation import AgentTask
from app.llm.base import ChatMessage, ModelInfo, PreparedGeneration


def _parse_events(text: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    event = None
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and event:
            frames.append((event, json.loads(line.split(":", 1)[1].strip())))
    return frames


def _sample(name: str, **labels: str) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


class GatedLLM:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        self.started.set()
        yield "A"
        await self.release.wait()
        yield "B"


async def _start_generation(env, user, principal: Principal):
    runner: GenerationRunner = env.app.state.generation_runner
    llm = GatedLLM()
    runner.llm_client = llm
    model = runner.resolve_model("research", None)

    async def prepare() -> PreparedGeneration:
        return PreparedGeneration(messages=[ChatMessage(role="user", content="x")])

    async def persist(text: str, prepared: PreparedGeneration) -> dict:
        return {"id": str(uuid4())}

    spec = GenerationSpec(
        intent="research", task_input={"topic": "cancel"}, prepare=prepare, persist=persist
    )
    slot = await runner.acquire_slot(principal)
    task = await runner.create_task(principal, spec, model, None)
    stream = runner.stream(spec, principal, model, task, slot, None)
    meta = await anext(stream)
    assert "meta" in meta
    await asyncio.wait_for(llm.started.wait(), timeout=2.0)
    return runner, stream, task


async def test_cancel_generation_task_writes_terminal_state(
    env, create_user, login, serialized_data_layer
):
    user = await create_user("cancel-gen")
    auth = {"Authorization": f"Bearer {(await login('cancel-gen'))['accessToken']}"}
    principal = Principal(
        user_id=user.id,
        tenant_id=user.tenant_id,
        role=user.role,
        scopes=("research:rw",),
    )
    runner, stream, task = await _start_generation(env, user, principal)
    task_id = task["id"]
    signaled_before = _sample(
        "stone_task_cancel_requests_total", type="research", result="signaled"
    )
    conflict_before = _sample(
        "stone_task_cancel_requests_total", type="research", result="conflict"
    )
    confirmed_before = _sample(
        "stone_task_cancel_outcomes_total", type="research", outcome="confirmed"
    )
    observed_before = _sample("stone_task_cancel_observed_total", type="research")

    response = await env.client.post(f"/api/v1/tasks/{task_id}/cancel", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "failed"
    assert body["result"]["error"] == "cancelled"
    assert _sample("stone_task_cancel_requests_total", type="research", result="signaled") == (
        signaled_before + 1
    )
    assert _sample("stone_task_cancel_outcomes_total", type="research", outcome="confirmed") == (
        confirmed_before + 1
    )
    assert _sample("stone_task_cancel_observed_total", type="research") == observed_before + 1

    frames: list[tuple[str, dict]] = []
    async for chunk in stream:
        frames.extend(_parse_events(chunk))
    assert frames[-1] == (
        "error",
        {"code": "cancelled", "message": "Generation cancelled", "retryable": False},
    )
    await runner.wait_idle()

    assert await env.redis.exists(CancellationStore.key(task_id)) == 0

    replay = await env.client.get(f"/api/v1/stream/{task_id}", headers=auth)
    assert replay.status_code == 200
    replayed = _parse_events(replay.text)
    assert replayed[-1][0] == "error"
    assert replayed[-1][1]["code"] == "cancelled"

    again = await env.client.post(f"/api/v1/tasks/{task_id}/cancel", headers=auth)
    assert again.status_code == 409
    assert _sample("stone_task_cancel_requests_total", type="research", result="conflict") == (
        conflict_before + 1
    )


async def test_cancel_requires_owner_and_generation_type(
    env, create_user, login, serialized_data_layer
):
    owner = await create_user("cancel-owner")
    await create_user("cancel-other")
    owner_auth = {"Authorization": f"Bearer {(await login('cancel-owner'))['accessToken']}"}
    other_auth = {"Authorization": f"Bearer {(await login('cancel-other'))['accessToken']}"}
    principal = Principal(
        user_id=owner.id,
        tenant_id=owner.tenant_id,
        role=owner.role,
        scopes=("research:rw",),
    )
    runner, stream, task = await _start_generation(env, owner, principal)

    hidden = await env.client.post(f"/api/v1/tasks/{task['id']}/cancel", headers=other_auth)
    assert hidden.status_code == 404

    async with env.session_factory() as session:
        video_task = AgentTask(
            tenant_id=owner.tenant_id,
            user_id=owner.id,
            type="video",
            input={"brief": "x"},
            status="running",
        )
        session.add(video_task)
        await session.commit()
        await session.refresh(video_task)
        video_task_id = video_task.id

    wrong_type = await env.client.post(f"/api/v1/tasks/{video_task_id}/cancel", headers=owner_auth)
    assert wrong_type.status_code == 400
    assert wrong_type.json()["details"]["reason"] == "task_not_cancellable"

    await env.client.post(f"/api/v1/tasks/{task['id']}/cancel", headers=owner_auth)
    async for _ in stream:
        pass
    await runner.wait_idle()
