from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from app.agents.generation import GenerationRunner
from app.common import metrics
from app.common.errors import ServiceUnavailable
from app.common.shutdown import ShutdownBudget, cancel_tasks, wait_bounded


def _value(name: str, labels: dict[str, str] | None = None) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


def _duration_count(component: str) -> float:
    return _value("stone_shutdown_duration_seconds_count", {"component": component})


async def test_wait_bounded_completes() -> None:
    before = _duration_count("quick")
    assert await wait_bounded("quick", asyncio.sleep(0), timeout_seconds=1.0) is True
    assert _duration_count("quick") == before + 1
    assert _value("stone_shutdown_phases_timed_out_total", {"component": "quick"}) == 0


async def test_wait_bounded_consumes_exception(caplog: pytest.LogCaptureFixture) -> None:
    async def fail() -> None:
        raise ValueError("boom")

    with caplog.at_level(logging.WARNING):
        assert await wait_bounded("failing", fail(), timeout_seconds=1.0) is True
    assert "failing failed during shutdown" in caplog.text


async def test_wait_bounded_times_out_and_cancels() -> None:
    cancelled = asyncio.Event()

    async def block() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    loop = asyncio.get_running_loop()
    started = loop.time()
    assert await wait_bounded("blocked", block(), timeout_seconds=0.05) is False
    assert loop.time() - started < 0.5
    await asyncio.sleep(0)
    assert cancelled.is_set()
    assert _value("stone_shutdown_phases_timed_out_total", {"component": "blocked"}) == 1
    assert _duration_count("blocked") == 1


async def test_wait_bounded_abandons_cancellation_resistant_task() -> None:
    task: asyncio.Task[None] | None = None

    async def stubborn() -> None:
        nonlocal task
        task = asyncio.current_task()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            await asyncio.sleep(60)

    loop = asyncio.get_running_loop()
    started = loop.time()
    assert await wait_bounded("stubborn", stubborn(), timeout_seconds=0.01) is False
    assert loop.time() - started < 0.5
    assert task is not None

    # The helper does not wait for cancellation; let the first CancelledError
    # land inside the except block, then cancel the second sleep and clean up.
    await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.wait({task}, timeout=0.5)
    if not task.done():
        task.cancel()
        await asyncio.wait({task}, timeout=1.0)
    assert task.done()


async def test_wait_bounded_zero_timeout_cancels_immediately() -> None:
    loop = asyncio.get_running_loop()
    started = loop.time()
    assert await wait_bounded("immediate", asyncio.sleep(60), timeout_seconds=0.0) is False
    assert loop.time() - started < 0.2
    # A zero budget is an explicit "cancel now", not an exceeded budget.
    assert _duration_count("immediate") == 1
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_shutdown_phases_timed_out_total", {"component": "immediate"}
        )
        is None
    )


async def test_shutdown_budget_counts_down() -> None:
    budget = ShutdownBudget(0.05)
    assert budget.remaining() > 0
    await asyncio.sleep(0.06)
    assert budget.remaining() == 0.0


async def test_cancel_tasks_waits_and_cancels() -> None:
    async def block() -> None:
        await asyncio.sleep(60)

    tasks = {asyncio.create_task(block()), asyncio.create_task(block())}
    await cancel_tasks("test", tasks, timeout_seconds=1.0)
    assert all(task.cancelled() for task in tasks)
    assert _duration_count("test") == 1
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_shutdown_abandoned_tasks_total", {"component": "test"}
        )
        is None
    )


async def test_cancel_tasks_counts_tasks_that_outlive_the_budget() -> None:
    async def stubborn() -> None:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            await asyncio.sleep(1)

    task = asyncio.create_task(stubborn())
    # Let the task start so cancellation is delivered inside the try block.
    await asyncio.sleep(0)
    await cancel_tasks("abandoning", {task}, timeout_seconds=0.01)
    assert task.cancelled() is False
    assert _value("stone_shutdown_abandoned_tasks_total", {"component": "abandoning"}) == 1
    assert _value("stone_shutdown_phases_timed_out_total", {"component": "abandoning"}) == 1
    assert _duration_count("abandoning") == 1

    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def _runner() -> GenerationRunner:
    return GenerationRunner(
        settings=SimpleNamespace(  # type: ignore[arg-type]
            cancellation_ttl_seconds=3600,
            redis_operation_timeout_seconds=0.5,
        ),
        redis=object(),  # type: ignore[arg-type]
        data_layer=object(),  # type: ignore[arg-type]
        registry=object(),  # type: ignore[arg-type]
        llm_client=None,
        clock=object(),  # type: ignore[arg-type]
        task_stream=object(),  # type: ignore[arg-type]
    )


async def test_generation_shutdown_cancels_tasks() -> None:
    runner = _runner()
    task = asyncio.create_task(asyncio.sleep(60))
    runner._tasks.add(task)

    await runner.shutdown(timeout_seconds=1.0)

    assert task.cancelled()
    assert runner._tasks == set()


async def test_generation_wait_idle_honours_timeout() -> None:
    runner = _runner()
    task = asyncio.create_task(asyncio.sleep(60))
    runner._tasks.add(task)

    assert await runner.wait_idle(timeout_seconds=0.01) is False
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    runner._tasks.clear()


async def test_generation_refuses_new_tasks_after_shutdown_begins() -> None:
    runner = _runner()
    runner.begin_shutdown()

    with pytest.raises(ServiceUnavailable):
        await runner.create_task(object(), object(), object(), None)  # type: ignore[arg-type]
