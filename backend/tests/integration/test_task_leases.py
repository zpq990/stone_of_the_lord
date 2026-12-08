"""Integration tests for task ownership leases, heartbeat and reconciliation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from app.common import metrics
from app.common.errors import LeaseLost
from app.data_layer.generation_maintenance import reconcile_stale_generation_tasks
from app.data_layer.leases import TaskLeaseHeartbeat
from app.data_layer.models.generation import AgentTask
from app.data_layer.models.orchestration import OrchestrationRun, OrchestrationStep
from app.data_layer.models.video import VideoTask
from app.data_layer.orchestration_maintenance import reconcile_stale_orchestration_runs
from app.data_layer.video_maintenance import reconcile_stale_video_jobs
from tests.conftest import TestEnv as Env

OWNER_A = "worker-a"
OWNER_B = "worker-b"


def _now() -> datetime:
    return datetime.now(UTC)


def _lease(*, expired: bool) -> datetime:
    return _now() - timedelta(minutes=5) if expired else _now() + timedelta(minutes=5)


def _sample(name: str, **labels: str) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


async def _add_agent_task(
    env: Env,
    user,
    *,
    task_type: str = "research",
    status: str = "running",
    owner_id: str | None = OWNER_A,
    lease_expires_at: datetime | None,
    heartbeat_at: datetime | None = None,
    result: dict | None = None,
) -> UUID:
    async with env.session_factory() as session:
        task = AgentTask(
            tenant_id=user.tenant_id,
            user_id=user.id,
            type=task_type,
            input={},
            status=status,
            result=result,
            owner_id=owner_id,
            lease_expires_at=lease_expires_at,
            heartbeat_at=heartbeat_at,
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)
        return task.id


async def _add_video_task(
    env: Env,
    user,
    *,
    owner_id: str | None = OWNER_A,
    lease_expires_at: datetime | None,
    status: str = "running",
) -> tuple[UUID, UUID]:
    task_id = await _add_agent_task(
        env,
        user,
        task_type="video",
        owner_id=owner_id,
        lease_expires_at=lease_expires_at,
    )
    async with env.session_factory() as session:
        video = VideoTask(
            tenant_id=user.tenant_id,
            user_id=user.id,
            agent_task_id=task_id,
            status=status,
            brief="lease video",
            owner_id=owner_id,
            lease_expires_at=lease_expires_at,
        )
        session.add(video)
        await session.commit()
        await session.refresh(video)
        return task_id, video.id


async def _add_orchestration_run(
    env: Env,
    user,
    *,
    owner_id: str | None = OWNER_A,
    lease_expires_at: datetime | None,
    status: str = "running",
) -> tuple[UUID, UUID, UUID]:
    task_id = await _add_agent_task(
        env,
        user,
        task_type="orchestration",
        owner_id=owner_id,
        lease_expires_at=lease_expires_at,
    )
    async with env.session_factory() as session:
        run = OrchestrationRun(
            tenant_id=user.tenant_id,
            user_id=user.id,
            agent_task_id=task_id,
            status=status,
            brief="lease run",
            owner_id=owner_id,
            lease_expires_at=lease_expires_at,
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)
        step = OrchestrationStep(
            tenant_id=user.tenant_id,
            user_id=user.id,
            run_id=run.id,
            seq=1,
            name="video",
            status=status,
        )
        session.add(step)
        await session.commit()
        await session.refresh(step)
        return task_id, run.id, step.id


async def _get(env: Env, model, pk: UUID):
    async with env.session_factory() as session:
        return await session.get(model, pk)


async def test_heartbeat_renews_only_owned_active_rows(env, create_user):
    user = await create_user("lease_heartbeat")
    past = _lease(expired=True)

    agent_a = await _add_agent_task(env, user, lease_expires_at=past)
    _, video_a = await _add_video_task(env, user, lease_expires_at=past)
    _, run_a, _ = await _add_orchestration_run(env, user, lease_expires_at=past)
    agent_b = await _add_agent_task(env, user, owner_id=OWNER_B, lease_expires_at=past)
    _, video_b = await _add_video_task(env, user, owner_id=OWNER_B, lease_expires_at=past)
    _, run_b, _ = await _add_orchestration_run(env, user, owner_id=OWNER_B, lease_expires_at=past)

    heartbeat = TaskLeaseHeartbeat(
        env.app.state.uow_factory,
        env.app.state.clock,
        owner_id=OWNER_A,
        ttl_seconds=90,
        interval_seconds=20,
    )
    # Three agent tasks (research, video parent, orchestration parent) plus
    # one video_task and one orchestration_run belong to OWNER_A.
    renewed = {
        entity: _sample("stone_task_lease_renewed_total", entity=entity)
        for entity in ("agent_task", "video_task", "orchestration_run")
    }
    beats = _sample("stone_task_lease_heartbeat_duration_seconds_count")
    last_success = _sample("stone_task_lease_heartbeat_last_success_timestamp_seconds")
    assert await heartbeat.beat() == 5
    assert _sample("stone_task_lease_heartbeat_duration_seconds_count") == beats + 1
    assert _sample("stone_task_lease_heartbeat_last_success_timestamp_seconds") > last_success
    assert _sample("stone_task_lease_renewed_total", entity="agent_task") == (
        renewed["agent_task"] + 3
    )
    assert _sample("stone_task_lease_renewed_total", entity="video_task") == (
        renewed["video_task"] + 1
    )
    assert _sample("stone_task_lease_renewed_total", entity="orchestration_run") == (
        renewed["orchestration_run"] + 1
    )

    now = _now()
    for model, pk in ((AgentTask, agent_a), (VideoTask, video_a), (OrchestrationRun, run_a)):
        row = await _get(env, model, pk)
        assert row is not None
        assert row.lease_expires_at is not None
        assert row.lease_expires_at > now
        assert row.heartbeat_at is not None
        assert row.heartbeat_at > past
    for model, pk in ((AgentTask, agent_b), (VideoTask, video_b), (OrchestrationRun, run_b)):
        row = await _get(env, model, pk)
        assert row is not None
        assert row.lease_expires_at is not None
        assert abs((row.lease_expires_at - past).total_seconds()) < 0.001


async def test_heartbeat_not_before_skips_rows_from_previous_process(env, create_user):
    user = await create_user("lease_not_before")
    old_heartbeat = _now() - timedelta(hours=1)
    old = await _add_agent_task(
        env,
        user,
        lease_expires_at=_lease(expired=True),
        heartbeat_at=old_heartbeat,
    )
    fresh = await _add_agent_task(
        env,
        user,
        lease_expires_at=_lease(expired=True),
        heartbeat_at=_now(),
    )

    heartbeat = TaskLeaseHeartbeat(
        env.app.state.uow_factory,
        env.app.state.clock,
        owner_id=OWNER_A,
        ttl_seconds=90,
        interval_seconds=20,
        not_before=_now() - timedelta(minutes=1),
    )
    assert await heartbeat.beat() == 1

    old_row = await _get(env, AgentTask, old)
    assert old_row is not None
    assert old_row.heartbeat_at is not None
    assert abs((old_row.heartbeat_at - old_heartbeat).total_seconds()) < 0.001
    assert old_row.lease_expires_at is not None
    assert old_row.lease_expires_at < _now()

    fresh_row = await _get(env, AgentTask, fresh)
    assert fresh_row is not None
    assert fresh_row.lease_expires_at is not None
    assert fresh_row.lease_expires_at > _now()


async def test_video_reconcile_respects_leases(env, create_user):
    user = await create_user("lease_video_reconcile")
    live_task, live_video = await _add_video_task(env, user, lease_expires_at=_lease(expired=False))
    expired_task, expired_video = await _add_video_task(
        env, user, lease_expires_at=_lease(expired=True)
    )
    legacy_task, legacy_video = await _add_video_task(env, user, lease_expires_at=None)
    expired_before = _sample(
        "stone_task_reconcile_recovered_total", kind="video", reason="lease_expired"
    )
    restarted_before = _sample(
        "stone_task_reconcile_recovered_total", kind="video", reason="server_restarted"
    )

    count = await reconcile_stale_video_jobs(env.app.state.uow_factory)

    assert count == 4
    assert _sample(
        "stone_task_reconcile_recovered_total", kind="video", reason="lease_expired"
    ) == (expired_before + 2)
    assert _sample(
        "stone_task_reconcile_recovered_total", kind="video", reason="server_restarted"
    ) == (restarted_before + 2)
    assert (await _get(env, AgentTask, live_task)).status == "running"
    assert (await _get(env, VideoTask, live_video)).status == "running"

    expired = await _get(env, VideoTask, expired_video)
    assert expired is not None
    assert expired.status == "failed"
    assert expired.error == "lease_expired"
    expired_agent = await _get(env, AgentTask, expired_task)
    assert expired_agent is not None
    assert expired_agent.status == "failed"
    assert expired_agent.result is not None
    assert expired_agent.result["error"] == "lease_expired"

    legacy = await _get(env, VideoTask, legacy_video)
    assert legacy is not None
    assert legacy.status == "failed"
    assert legacy.error == "server_restarted"
    legacy_agent = await _get(env, AgentTask, legacy_task)
    assert legacy_agent is not None
    assert legacy_agent.result is not None
    assert legacy_agent.result["error"] == "server_restarted"


async def test_generation_reconcile_handles_only_agent_tasks(env, create_user):
    user = await create_user("lease_generation_reconcile")
    expired = await _add_agent_task(
        env, user, task_type="research", lease_expires_at=_lease(expired=True)
    )
    legacy = await _add_agent_task(env, user, task_type="copywriting", lease_expires_at=None)
    video = await _add_agent_task(
        env, user, task_type="video", lease_expires_at=_lease(expired=True)
    )
    live = await _add_agent_task(
        env, user, task_type="research", lease_expires_at=_lease(expired=False)
    )
    expired_before = _sample(
        "stone_task_reconcile_recovered_total", kind="generation", reason="lease_expired"
    )
    restarted_before = _sample(
        "stone_task_reconcile_recovered_total", kind="generation", reason="server_restarted"
    )

    count = await reconcile_stale_generation_tasks(env.app.state.uow_factory)

    assert count == 2
    assert _sample(
        "stone_task_reconcile_recovered_total", kind="generation", reason="lease_expired"
    ) == (expired_before + 1)
    assert _sample(
        "stone_task_reconcile_recovered_total", kind="generation", reason="server_restarted"
    ) == (restarted_before + 1)
    expired_row = await _get(env, AgentTask, expired)
    assert expired_row is not None
    assert expired_row.status == "failed"
    assert expired_row.result is not None
    assert expired_row.result["error"] == "lease_expired"

    legacy_row = await _get(env, AgentTask, legacy)
    assert legacy_row is not None
    assert legacy_row.status == "failed"
    assert legacy_row.result is not None
    assert legacy_row.result["error"] == "server_restarted"

    assert (await _get(env, AgentTask, video)).status == "running"
    assert (await _get(env, AgentTask, live)).status == "running"


async def test_orchestration_reconcile_follows_run_lease(env, create_user):
    user = await create_user("lease_orchestration_reconcile")
    live_task, live_run, live_step = await _add_orchestration_run(
        env, user, lease_expires_at=_lease(expired=False)
    )
    expired_task, expired_run, expired_step = await _add_orchestration_run(
        env, user, lease_expires_at=_lease(expired=True)
    )
    legacy_task, legacy_run, legacy_step = await _add_orchestration_run(
        env, user, lease_expires_at=None
    )
    expired_before = _sample(
        "stone_task_reconcile_recovered_total", kind="orchestration", reason="lease_expired"
    )
    restarted_before = _sample(
        "stone_task_reconcile_recovered_total", kind="orchestration", reason="server_restarted"
    )

    count = await reconcile_stale_orchestration_runs(env.app.state.uow_factory)

    assert count == 6
    assert _sample(
        "stone_task_reconcile_recovered_total", kind="orchestration", reason="lease_expired"
    ) == (expired_before + 3)
    assert _sample(
        "stone_task_reconcile_recovered_total", kind="orchestration", reason="server_restarted"
    ) == (restarted_before + 3)
    live = await _get(env, OrchestrationRun, live_run)
    assert live is not None
    assert live.status == "running"
    assert (await _get(env, OrchestrationStep, live_step)).status == "running"
    assert (await _get(env, AgentTask, live_task)).status == "running"

    expired = await _get(env, OrchestrationRun, expired_run)
    assert expired is not None
    assert expired.status == "failed"
    assert expired.error == "lease_expired"
    expired_step_row = await _get(env, OrchestrationStep, expired_step)
    assert expired_step_row is not None
    assert expired_step_row.status == "failed"
    assert expired_step_row.error == "lease_expired"
    assert (await _get(env, AgentTask, expired_task)).status == "failed"

    legacy = await _get(env, OrchestrationRun, legacy_run)
    assert legacy is not None
    assert legacy.status == "failed"
    assert legacy.error == "server_restarted"
    legacy_step_row = await _get(env, OrchestrationStep, legacy_step)
    assert legacy_step_row is not None
    assert legacy_step_row.error == "server_restarted"
    assert (await _get(env, AgentTask, legacy_task)).status == "failed"


async def test_fenced_update_rejects_reconciled_task(env, create_user):
    user = await create_user("lease_fencing")
    task_id = await _add_agent_task(
        env, user, task_type="research", lease_expires_at=_lease(expired=True)
    )
    recovered_before = _sample(
        "stone_task_reconcile_recovered_total", kind="generation", reason="lease_expired"
    )
    await reconcile_stale_generation_tasks(env.app.state.uow_factory)
    assert _sample(
        "stone_task_reconcile_recovered_total", kind="generation", reason="lease_expired"
    ) == (recovered_before + 1)

    with pytest.raises(LeaseLost):
        await env.app.state.data_layer.update(
            "agent_task",
            task_id,
            user.tenant_id,
            user.id,
            {"status": "completed", "result": {"ok": True}},
            expected={"owner_id": OWNER_A, "status": ("queued", "running")},
        )

    row = await _get(env, AgentTask, task_id)
    assert row is not None
    assert row.status == "failed"

    running_id = await _add_agent_task(
        env, user, task_type="research", lease_expires_at=_lease(expired=False)
    )
    updated = await env.app.state.data_layer.update(
        "agent_task",
        running_id,
        user.tenant_id,
        user.id,
        {"status": "completed"},
        expected={"owner_id": OWNER_A, "status": ("queued", "running")},
    )
    assert updated["status"] == "completed"


async def test_fenced_update_rejects_foreign_owner(env, create_user):
    user = await create_user("lease_foreign_owner")
    task_id = await _add_agent_task(env, user, lease_expires_at=_lease(expired=False))
    before = _sample("stone_task_lease_lost_total", entity="agent_task")

    with pytest.raises(LeaseLost):
        await env.app.state.data_layer.update(
            "agent_task",
            task_id,
            user.tenant_id,
            user.id,
            {"status": "completed"},
            expected={"owner_id": OWNER_B, "status": ("queued", "running")},
        )
    assert _sample("stone_task_lease_lost_total", entity="agent_task") == before + 1

    row = await _get(env, AgentTask, task_id)
    assert row is not None
    assert row.status == "running"
