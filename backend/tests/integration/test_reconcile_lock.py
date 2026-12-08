from __future__ import annotations

import asyncio
import random
from typing import Any

from app.common import metrics
from app.data_layer import task_maintenance


def _sample(result: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value("stone_task_reconcile_cycles_total", {"result": result})
        or 0.0
    )


def test_next_delay_stays_within_jitter_bounds() -> None:
    rng = random.Random(0)
    delays = [task_maintenance._next_delay(30.0, rng) for _ in range(100)]

    assert all(24.0 <= delay <= 36.0 for delay in delays)
    assert len(set(delays)) > 1


async def test_reconciliation_lock_is_exclusive(env: Any) -> None:
    engine = env.app.state.engine

    async with task_maintenance.reconciliation_lock(engine) as first:
        assert first is True
        async with task_maintenance.reconciliation_lock(engine) as second:
            assert second is False

    async with task_maintenance.reconciliation_lock(engine) as third:
        assert third is True


async def test_reconcile_cycle_skips_when_lock_held(env: Any, monkeypatch: Any) -> None:
    calls = 0

    async def fake_reconcile(uow_factory: Any) -> int:
        nonlocal calls
        calls += 1
        return 3

    monkeypatch.setattr(task_maintenance, "reconcile_stale_tasks", fake_reconcile)
    engine = env.app.state.engine
    uow_factory = env.app.state.uow_factory
    skipped_before = _sample("skipped")
    executed_before = _sample("executed")

    async with task_maintenance.reconciliation_lock(engine) as acquired:
        assert acquired is True
        assert await task_maintenance.run_reconcile_cycle(engine, uow_factory) is None

    assert calls == 0
    assert _sample("skipped") == skipped_before + 1
    assert await task_maintenance.run_reconcile_cycle(engine, uow_factory) == 3
    assert calls == 1
    assert _sample("executed") == executed_before + 1


async def test_reconcile_cycles_run_serially(env: Any, monkeypatch: Any) -> None:
    calls = 0
    started = asyncio.Event()

    async def slow_reconcile(uow_factory: Any) -> int:
        nonlocal calls
        calls += 1
        started.set()
        await asyncio.sleep(0.2)
        return 1

    monkeypatch.setattr(task_maintenance, "reconcile_stale_tasks", slow_reconcile)
    engine = env.app.state.engine
    uow_factory = env.app.state.uow_factory

    first = asyncio.create_task(task_maintenance.run_reconcile_cycle(engine, uow_factory))
    await asyncio.wait_for(started.wait(), timeout=2.0)
    second = await task_maintenance.run_reconcile_cycle(engine, uow_factory)
    first_result = await asyncio.wait_for(first, timeout=2.0)

    assert first_result == 1
    assert second is None
    assert calls == 1


async def test_reconcile_cycle_fails_open_when_lock_errors(env: Any, monkeypatch: Any) -> None:
    calls = 0

    async def fake_reconcile(uow_factory: Any) -> int:
        nonlocal calls
        calls += 1
        return 5

    class FailingLock:
        async def __aenter__(self) -> bool:
            raise RuntimeError("lock backend down")

        async def __aexit__(self, *exc: Any) -> bool:
            return False

    monkeypatch.setattr(task_maintenance, "reconcile_stale_tasks", fake_reconcile)
    monkeypatch.setattr(task_maintenance, "reconciliation_lock", lambda engine: FailingLock())
    lock_error_before = _sample("lock_error")

    result = await task_maintenance.run_reconcile_cycle(
        env.app.state.engine, env.app.state.uow_factory
    )
    assert result == 5
    assert calls == 1
    assert _sample("lock_error") == lock_error_before + 1


async def test_reconcile_stale_tasks_isolates_and_counts_failures(
    monkeypatch: Any,
) -> None:
    calls: list[str] = []

    async def failing_video(uow_factory: Any) -> int:
        calls.append("video")
        raise RuntimeError("video reconciler down")

    async def ok_orchestration(uow_factory: Any) -> int:
        calls.append("orchestration")
        return 2

    async def ok_generation(uow_factory: Any) -> int:
        calls.append("generation")
        return 3

    monkeypatch.setattr(task_maintenance, "reconcile_stale_video_jobs", failing_video)
    monkeypatch.setattr(task_maintenance, "reconcile_stale_orchestration_runs", ok_orchestration)
    monkeypatch.setattr(task_maintenance, "reconcile_stale_generation_tasks", ok_generation)
    failures_before = (
        metrics.REGISTRY.get_sample_value("stone_task_reconcile_failures_total", {"kind": "video"})
        or 0.0
    )

    assert await task_maintenance.reconcile_stale_tasks(object()) == 5  # type: ignore[arg-type]

    assert calls == ["video", "orchestration", "generation"]
    assert (
        metrics.REGISTRY.get_sample_value("stone_task_reconcile_failures_total", {"kind": "video"})
        == failures_before + 1
    )
