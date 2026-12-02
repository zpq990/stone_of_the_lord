"""In-memory circuit breaker used by the gateway pipeline."""

from __future__ import annotations

import time
from collections.abc import Callable
from enum import StrEnum

from app.core.config import Settings


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Per-intent breaker with a single half-open probe by default.

    Only upstream failures should call ``record_failure``; client errors and
    configuration errors must not open the circuit.
    """

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        cooldown_seconds: float = 30.0,
        half_open_probes: int = 1,
        enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.half_open_probes = half_open_probes
        self.enabled = enabled
        self._clock = clock
        self._state = BreakerState.CLOSED
        self._failures = 0
        self._probes = 0
        self._opened_at = 0.0

    @classmethod
    def from_settings(cls, settings: Settings) -> CircuitBreaker:
        return cls(
            failure_threshold=settings.gateway_breaker_failure_threshold,
            cooldown_seconds=settings.gateway_breaker_cooldown_seconds,
            half_open_probes=settings.gateway_breaker_half_open_probes,
            enabled=settings.gateway_breaker_enabled,
        )

    @property
    def state(self) -> BreakerState:
        return self._state

    @property
    def failures(self) -> int:
        return self._failures

    def allow(self) -> tuple[bool, float]:
        """Return ``(allowed, retry_after_seconds)`` and move OPEN -> HALF_OPEN."""
        if not self.enabled:
            return True, 0.0

        now = self._clock()
        if self._state is BreakerState.OPEN:
            elapsed = now - self._opened_at
            if elapsed < self.cooldown_seconds:
                return False, self.cooldown_seconds - elapsed
            self._state = BreakerState.HALF_OPEN
            self._probes = 0

        if self._state is BreakerState.HALF_OPEN:
            if self._probes >= self.half_open_probes:
                return False, max(1.0, self.cooldown_seconds - (now - self._opened_at))
            self._probes += 1

        return True, 0.0

    def record_success(self) -> None:
        if not self.enabled:
            return
        self._state = BreakerState.CLOSED
        self._failures = 0
        self._probes = 0
        self._opened_at = 0.0

    def record_failure(self) -> None:
        if not self.enabled:
            return
        self._failures += 1
        if self._state is BreakerState.HALF_OPEN:
            self._open()
        elif self._state is BreakerState.CLOSED and self._failures >= self.failure_threshold:
            self._open()

    def _open(self) -> None:
        self._state = BreakerState.OPEN
        self._opened_at = self._clock()
        self._probes = 0
