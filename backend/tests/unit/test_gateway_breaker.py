from __future__ import annotations

from app.orchestration.breaker import BreakerState, CircuitBreaker


class FakeClock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_opens_after_threshold_and_reports_retry_after() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=3, cooldown_seconds=10.0, clock=clock)

    for _ in range(3):
        assert breaker.allow() == (True, 0.0)
        breaker.record_failure()

    assert breaker.state is BreakerState.OPEN
    allowed, retry_after = breaker.allow()
    assert allowed is False
    assert retry_after == 10.0

    clock.now += 4.0
    allowed, retry_after = breaker.allow()
    assert allowed is False
    assert retry_after == 6.0


def test_half_open_allows_single_probe_and_success_closes() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=10.0, clock=clock)
    breaker.record_failure()

    clock.now += 10.0
    assert breaker.allow() == (True, 0.0)
    assert breaker.state is BreakerState.HALF_OPEN

    allowed, retry_after = breaker.allow()
    assert allowed is False
    assert retry_after >= 1.0

    breaker.record_success()
    assert breaker.state is BreakerState.CLOSED
    assert breaker.failures == 0


def test_half_open_failure_reopens() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=10.0, clock=clock)
    breaker.record_failure()

    clock.now += 10.0
    assert breaker.allow()[0] is True
    breaker.record_failure()

    assert breaker.state is BreakerState.OPEN
    assert breaker.allow()[0] is False


def test_disabled_breaker_always_allows() -> None:
    breaker = CircuitBreaker(enabled=False, failure_threshold=1)
    for _ in range(5):
        breaker.record_failure()

    assert breaker.allow() == (True, 0.0)
