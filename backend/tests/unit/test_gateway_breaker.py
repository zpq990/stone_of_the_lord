from __future__ import annotations

from app.common import metrics
from app.orchestration.breaker import BreakerState, CircuitBreaker


def _state(intent: str = "research") -> float:
    return (
        metrics.REGISTRY.get_sample_value("stone_gateway_breaker_state", {"intent": intent}) or 0.0
    )


class FakeClock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


async def test_opens_after_threshold_and_reports_retry_after() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(
        intent="breaker-open", failure_threshold=3, cooldown_seconds=10.0, clock=clock
    )
    assert _state("breaker-open") == 0.0

    for _ in range(3):
        assert await breaker.allow() == (True, 0.0)
        await breaker.record_failure()

    assert breaker.state is BreakerState.OPEN
    assert _state("breaker-open") == 2.0
    allowed, retry_after = await breaker.allow()
    assert allowed is False
    assert retry_after == 10.0

    clock.now += 4.0
    allowed, retry_after = await breaker.allow()
    assert allowed is False
    assert retry_after == 6.0


async def test_half_open_allows_single_probe_and_success_closes() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(
        intent="breaker-half",
        failure_threshold=1,
        cooldown_seconds=10.0,
        probe_lease_seconds=180.0,
        clock=clock,
    )
    await breaker.record_failure()

    clock.now += 10.0
    assert await breaker.allow() == (True, 0.0)
    assert breaker.state is BreakerState.HALF_OPEN
    assert _state("breaker-half") == 1.0

    allowed, retry_after = await breaker.allow()
    assert allowed is False
    assert retry_after == 180.0

    await breaker.record_success()
    assert breaker.state is BreakerState.CLOSED
    assert breaker.failures == 0
    assert _state("breaker-half") == 0.0


async def test_half_open_probe_lease_expiry_reopens() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(
        intent="research",
        failure_threshold=1,
        cooldown_seconds=10.0,
        probe_lease_seconds=5.0,
        clock=clock,
    )
    await breaker.record_failure()

    clock.now += 10.0
    assert await breaker.allow() == (True, 0.0)

    clock.now += 5.0
    allowed, retry_after = await breaker.allow()
    assert allowed is False
    assert retry_after == 10.0
    assert breaker.state is BreakerState.OPEN

    clock.now += 10.0
    assert await breaker.allow() == (True, 0.0)
    assert breaker.state is BreakerState.HALF_OPEN


async def test_half_open_failure_reopens() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(
        intent="research", failure_threshold=1, cooldown_seconds=10.0, clock=clock
    )
    await breaker.record_failure()

    clock.now += 10.0
    assert (await breaker.allow())[0] is True
    await breaker.record_failure()

    assert breaker.state is BreakerState.OPEN
    assert (await breaker.allow())[0] is False


async def test_success_in_open_is_ignored() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(
        intent="research", failure_threshold=1, cooldown_seconds=10.0, clock=clock
    )
    await breaker.record_failure()
    assert breaker.state is BreakerState.OPEN

    await breaker.record_success()
    assert breaker.state is BreakerState.OPEN


async def test_failure_in_open_does_not_extend_cooldown() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(
        intent="research", failure_threshold=1, cooldown_seconds=10.0, clock=clock
    )
    await breaker.record_failure()

    clock.now += 5.0
    await breaker.record_failure()

    clock.now += 5.0
    assert await breaker.allow() == (True, 0.0)
    assert breaker.state is BreakerState.HALF_OPEN


async def test_success_after_probe_lease_expiry_is_ignored() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(
        intent="research",
        failure_threshold=1,
        cooldown_seconds=10.0,
        probe_lease_seconds=5.0,
        clock=clock,
    )
    await breaker.record_failure()

    clock.now += 10.0
    assert await breaker.allow() == (True, 0.0)

    clock.now += 5.0
    await breaker.record_success()
    assert breaker.state is BreakerState.HALF_OPEN

    allowed, retry_after = await breaker.allow()
    assert allowed is False
    assert retry_after == 10.0
    assert breaker.state is BreakerState.OPEN


async def test_success_in_closed_resets_failures() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(
        intent="research", failure_threshold=3, cooldown_seconds=10.0, clock=clock
    )

    await breaker.record_failure()
    await breaker.record_failure()
    await breaker.record_success()
    assert breaker.failures == 0

    await breaker.record_failure()
    assert breaker.state is BreakerState.CLOSED


async def test_disabled_breaker_always_allows() -> None:
    breaker = CircuitBreaker(intent="research", enabled=False, failure_threshold=1)
    for _ in range(5):
        await breaker.record_failure()

    assert await breaker.allow() == (True, 0.0)
