"""Circuit breakers used by the gateway pipeline.

The in-memory implementation is used by tests and single-process setups; the
Redis implementation shares one state machine per intent across workers.
"""

from __future__ import annotations

import asyncio
import logging
import math
import random
import time
from collections.abc import Callable, Mapping
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Protocol

from redis.exceptions import WatchError

from app.common import metrics
from app.core.config import Settings

if TYPE_CHECKING:
    from redis.asyncio import Redis

logger = logging.getLogger(__name__)

BREAKER_KEY_PREFIX = "gateway:breaker:v1"
_STATE_TTL_GRACE_SECONDS = 60.0
_MAX_RETRIES = 10
_WARNING_INTERVAL_SECONDS = 60.0


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


_STATE_VALUES = {
    BreakerState.CLOSED: 0.0,
    BreakerState.HALF_OPEN: 1.0,
    BreakerState.OPEN: 2.0,
}


def _set_state_gauge(intent: str, state: BreakerState) -> None:
    metrics.GATEWAY_BREAKER_STATE.labels(intent=intent).set(_STATE_VALUES[state])


class Breaker(Protocol):
    @property
    def state(self) -> BreakerState: ...

    async def allow(self) -> tuple[bool, float]:
        """Return ``(allowed, retry_after_seconds)``."""

    async def record_success(self) -> None: ...

    async def record_failure(self) -> None: ...


class CircuitBreaker:
    """Per-intent breaker with a single half-open probe by default.

    Only upstream failures should call ``record_failure``; client errors and
    configuration errors must not open the circuit.

    A half-open probe holds a lease. If the probe never reports an outcome
    (crash, disconnect, hung upstream), the lease expires and the breaker
    re-opens instead of staying half-open forever.
    """

    def __init__(
        self,
        *,
        intent: str,
        failure_threshold: int = 5,
        cooldown_seconds: float = 30.0,
        half_open_probes: int = 1,
        probe_lease_seconds: float = 180.0,
        enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.intent = intent
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.half_open_probes = half_open_probes
        self.probe_lease_seconds = probe_lease_seconds
        self.enabled = enabled
        self._clock = clock
        self._state = BreakerState.CLOSED
        self._failures = 0
        self._probes = 0
        self._opened_at = 0.0
        self._probe_expires_at = 0.0
        self._set_state(BreakerState.CLOSED)

    @classmethod
    def from_settings(cls, settings: Settings, *, intent: str) -> CircuitBreaker:
        return cls(
            intent=intent,
            failure_threshold=settings.gateway_breaker_failure_threshold,
            cooldown_seconds=settings.gateway_breaker_cooldown_seconds,
            half_open_probes=settings.gateway_breaker_half_open_probes,
            probe_lease_seconds=settings.gateway_breaker_probe_lease_seconds,
            enabled=settings.gateway_breaker_enabled,
        )

    @property
    def state(self) -> BreakerState:
        return self._state

    @property
    def failures(self) -> int:
        return self._failures

    async def allow(self) -> tuple[bool, float]:
        """Return ``(allowed, retry_after_seconds)`` and move OPEN -> HALF_OPEN."""
        if not self.enabled:
            return True, 0.0

        now = self._clock()
        if self._state is BreakerState.OPEN:
            elapsed = now - self._opened_at
            if elapsed < self.cooldown_seconds:
                return False, self.cooldown_seconds - elapsed
            self._set_state(BreakerState.HALF_OPEN)
            self._probes = 0
            self._probe_expires_at = now + self.probe_lease_seconds

        if self._state is BreakerState.HALF_OPEN:
            if self._probes >= self.half_open_probes:
                if now >= self._probe_expires_at:
                    # The probe never reported back; treat it as a failure.
                    self._open(now)
                    return False, self.cooldown_seconds
                return False, max(1.0, self._probe_expires_at - now)
            self._probes += 1

        return True, 0.0

    async def record_success(self) -> None:
        if not self.enabled:
            return
        if self._state is BreakerState.OPEN:
            # A straggler admitted before OPEN must not close the circuit while
            # other workers are still observing failures.
            return
        if self._state is BreakerState.HALF_OPEN and self._clock() >= self._probe_expires_at:
            # The probe lease expired and was already treated as a failure.
            return
        self._set_state(BreakerState.CLOSED)
        self._failures = 0
        self._probes = 0
        self._opened_at = 0.0
        self._probe_expires_at = 0.0

    async def record_failure(self) -> None:
        if not self.enabled:
            return
        self._failures += 1
        if self._state is BreakerState.HALF_OPEN:
            self._open()
        elif self._state is BreakerState.CLOSED and self._failures >= self.failure_threshold:
            self._open()

    def _open(self, now: float | None = None) -> None:
        self._set_state(BreakerState.OPEN)
        self._opened_at = self._clock() if now is None else now
        self._probes = 0
        self._probe_expires_at = 0.0

    def _set_state(self, state: BreakerState) -> None:
        self._state = state
        _set_state_gauge(self.intent, state)


class RedisCircuitBreaker:
    """Circuit breaker backed by a Redis hash shared by all workers.

    The key is ``gateway:breaker:v1:{intent}``. Transitions use WATCH/MULTI so
    concurrent workers cannot both consume the same half-open probe. Healthy
    CLOSED traffic only performs one HGETALL and never creates the key.
    """

    def __init__(
        self,
        *,
        redis: Redis,
        intent: str,
        failure_threshold: int = 5,
        cooldown_seconds: float = 30.0,
        half_open_probes: int = 1,
        probe_lease_seconds: float = 180.0,
        state_ttl_seconds: int = 3600,
        redis_timeout_seconds: float = 0.5,
        enabled: bool = True,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.redis = redis
        self.intent = intent
        self.key = f"{BREAKER_KEY_PREFIX}:{intent}"
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.half_open_probes = half_open_probes
        self.probe_lease_seconds = probe_lease_seconds
        self.state_ttl_seconds = state_ttl_seconds
        self.redis_timeout_seconds = redis_timeout_seconds
        self.enabled = enabled
        self._clock = clock
        self._ttl_seconds = max(
            state_ttl_seconds,
            math.ceil(cooldown_seconds + probe_lease_seconds + _STATE_TTL_GRACE_SECONDS),
        )
        self._last_warning = 0.0
        self._last_state = BreakerState.CLOSED
        _set_state_gauge(self.intent, self._last_state)

    @classmethod
    def from_settings(cls, settings: Settings, *, intent: str, redis: Redis) -> RedisCircuitBreaker:
        return cls(
            redis=redis,
            intent=intent,
            failure_threshold=settings.gateway_breaker_failure_threshold,
            cooldown_seconds=settings.gateway_breaker_cooldown_seconds,
            half_open_probes=settings.gateway_breaker_half_open_probes,
            probe_lease_seconds=settings.gateway_breaker_probe_lease_seconds,
            state_ttl_seconds=settings.gateway_breaker_state_ttl_seconds,
            redis_timeout_seconds=settings.gateway_breaker_redis_timeout_seconds,
            enabled=settings.gateway_breaker_enabled,
        )

    @property
    def state(self) -> BreakerState:
        """Last state observed by this process (not a live Redis read)."""
        return self._last_state

    def _observe_state(self, state: BreakerState) -> None:
        self._last_state = state
        _set_state_gauge(self.intent, state)

    async def allow(self) -> tuple[bool, float]:
        if not self.enabled:
            return True, 0.0
        try:
            return await asyncio.wait_for(self._allow(), timeout=self.redis_timeout_seconds)
        except Exception:
            metrics.GATEWAY_BREAKER_FAIL_OPEN.labels(intent=self.intent, op="allow").inc()
            self._warn("gateway breaker unavailable; allowing request")
            return True, 0.0

    async def record_success(self) -> None:
        if not self.enabled:
            return
        try:
            await asyncio.wait_for(self._record_success(), timeout=self.redis_timeout_seconds)
        except Exception:
            metrics.GATEWAY_BREAKER_FAIL_OPEN.labels(intent=self.intent, op="record_success").inc()
            self._warn("gateway breaker unavailable; dropping success")

    async def record_failure(self) -> None:
        if not self.enabled:
            return
        try:
            await asyncio.wait_for(self._record_failure(), timeout=self.redis_timeout_seconds)
        except Exception:
            metrics.GATEWAY_BREAKER_FAIL_OPEN.labels(intent=self.intent, op="record_failure").inc()
            self._warn("gateway breaker unavailable; dropping failure")

    async def _allow(self) -> tuple[bool, float]:
        raw = await self.redis.hgetall(self.key)
        state, _, _, _, _ = _decode(raw)
        self._observe_state(state)
        if state is BreakerState.CLOSED:
            return True, 0.0

        for attempt in range(_MAX_RETRIES):
            try:
                async with self.redis.pipeline(transaction=True) as pipe:
                    await pipe.watch(self.key)
                    raw = await pipe.hgetall(self.key)
                    state, failures, opened_at, probes, probe_expires_at = _decode(raw)
                    self._observe_state(state)
                    if state is BreakerState.CLOSED:
                        return True, 0.0

                    now = await self._now()
                    if state is BreakerState.OPEN:
                        elapsed = now - opened_at
                        if elapsed < self.cooldown_seconds:
                            return False, self.cooldown_seconds - elapsed
                        state = BreakerState.HALF_OPEN
                        probes = self.half_open_probes
                        probe_expires_at = now + self.probe_lease_seconds
                        opened_at = 0.0
                        self._observe_state(state)
                        logger.info("gateway circuit half-open (intent=%s)", self.intent)

                    if probes <= 0:
                        if now < probe_expires_at:
                            return False, max(1.0, probe_expires_at - now)
                        self._queue_open(pipe, now, failures)
                        await pipe.execute()
                        self._observe_state(BreakerState.OPEN)
                        logger.info("gateway circuit probe expired (intent=%s)", self.intent)
                        return False, self.cooldown_seconds

                    self._queue_state(
                        pipe,
                        state=BreakerState.HALF_OPEN,
                        failures=failures,
                        opened_at=opened_at,
                        probes_remaining=probes - 1,
                        probe_expires_at=probe_expires_at,
                    )
                    await pipe.execute()
                    self._observe_state(BreakerState.HALF_OPEN)
                    return True, 0.0
            except WatchError:
                await self._backoff(attempt)

        self._warn("gateway breaker busy; allowing request")
        return True, 0.0

    async def _record_success(self) -> None:
        raw = await self.redis.hgetall(self.key)
        if not raw:
            return
        state, failures, _, _, probe_expires_at = _decode(raw)
        self._observe_state(state)
        if state is BreakerState.OPEN:
            return
        if state is BreakerState.CLOSED and failures == 0:
            return
        if state is BreakerState.HALF_OPEN and await self._now() >= probe_expires_at:
            return

        for attempt in range(_MAX_RETRIES):
            try:
                async with self.redis.pipeline(transaction=True) as pipe:
                    await pipe.watch(self.key)
                    raw = await pipe.hgetall(self.key)
                    if not raw:
                        return
                    state, failures, _, _, probe_expires_at = _decode(raw)
                    self._observe_state(state)
                    if state is BreakerState.OPEN:
                        return
                    if state is BreakerState.HALF_OPEN and await self._now() >= probe_expires_at:
                        return
                    pipe.multi()  # type: ignore[no-untyped-call]
                    pipe.delete(self.key)
                    await pipe.execute()
                    self._observe_state(BreakerState.CLOSED)
                    logger.info("gateway circuit closed (intent=%s)", self.intent)
                    return
            except WatchError:
                await self._backoff(attempt)

        self._warn("gateway breaker busy; dropping success")

    async def _record_failure(self) -> None:
        raw = await self.redis.hgetall(self.key)
        state, _, _, _, _ = _decode(raw)
        self._observe_state(state)
        if state is BreakerState.OPEN:
            return

        for attempt in range(_MAX_RETRIES):
            try:
                async with self.redis.pipeline(transaction=True) as pipe:
                    await pipe.watch(self.key)
                    raw = await pipe.hgetall(self.key)
                    state, failures, _, _, _ = _decode(raw)
                    self._observe_state(state)
                    if state is BreakerState.OPEN:
                        return

                    failures += 1
                    if state is BreakerState.HALF_OPEN or failures >= self.failure_threshold:
                        now = await self._now()
                        self._queue_open(pipe, now, failures)
                        await pipe.execute()
                        self._observe_state(BreakerState.OPEN)
                        logger.info("gateway circuit opened (intent=%s)", self.intent)
                        return

                    self._queue_state(
                        pipe,
                        state=BreakerState.CLOSED,
                        failures=failures,
                        opened_at=0.0,
                        probes_remaining=0,
                        probe_expires_at=0.0,
                    )
                    await pipe.execute()
                    self._observe_state(BreakerState.CLOSED)
                    return
            except WatchError:
                await self._backoff(attempt)

        self._warn("gateway breaker busy; dropping failure")

    async def _now(self) -> float:
        if self._clock is not None:
            return self._clock()
        seconds, microseconds = await self.redis.time()
        return float(seconds) + float(microseconds) / 1_000_000

    def _queue_open(self, pipe: Any, now: float, failures: int) -> None:
        self._queue_state(
            pipe,
            state=BreakerState.OPEN,
            failures=failures,
            opened_at=now,
            probes_remaining=0,
            probe_expires_at=0.0,
        )

    def _queue_state(
        self,
        pipe: Any,
        *,
        state: BreakerState,
        failures: int,
        opened_at: float,
        probes_remaining: int,
        probe_expires_at: float,
    ) -> None:
        pipe.multi()
        pipe.hset(
            self.key,
            mapping={
                "state": state.value,
                "failures": str(failures),
                "opened_at": f"{opened_at:.6f}",
                "probes_remaining": str(probes_remaining),
                "probe_expires_at": f"{probe_expires_at:.6f}",
            },
        )
        pipe.expire(self.key, self._ttl_seconds)

    async def _backoff(self, attempt: int) -> None:
        delay = min(0.01, 0.001 * (2 ** min(attempt, 4))) + random.uniform(0.0, 0.002)
        await asyncio.sleep(delay)

    def _warn(self, message: str) -> None:
        now = time.monotonic()
        if now - self._last_warning < _WARNING_INTERVAL_SECONDS:
            return
        self._last_warning = now
        logger.warning("%s (intent=%s)", message, self.intent)


def build_breaker(
    *,
    settings: Settings,
    intent: str,
    redis: Redis | None,
) -> Breaker:
    """Build the configured breaker for one intent."""
    if not settings.gateway_breaker_enabled:
        return CircuitBreaker(intent=intent, enabled=False)
    if settings.gateway_breaker_backend == "redis":
        if redis is None:
            logger.warning(
                "gateway breaker backend is redis but Redis is unavailable; "
                "using memory (intent=%s)",
                intent,
            )
        else:
            return RedisCircuitBreaker.from_settings(settings, intent=intent, redis=redis)
    return CircuitBreaker.from_settings(settings, intent=intent)


def _decode(raw: Mapping[Any, Any]) -> tuple[BreakerState, int, float, int, float]:
    state_raw = _as_str(_field(raw, "state")).lower()
    try:
        state = BreakerState(state_raw)
    except ValueError:
        state = BreakerState.CLOSED
    return (
        state,
        max(0, _as_int(_field(raw, "failures"))),
        max(0.0, _as_float(_field(raw, "opened_at"))),
        max(0, _as_int(_field(raw, "probes_remaining"))),
        max(0.0, _as_float(_field(raw, "probe_expires_at"))),
    )


def _field(raw: Mapping[Any, Any], name: str) -> Any:
    value = raw.get(name)
    if value is None:
        value = raw.get(name.encode())
    return value


def _as_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode()
    return str(value)


def _as_int(value: Any) -> int:
    try:
        return int(float(_as_str(value)))
    except (TypeError, ValueError):
        return 0


def _as_float(value: Any) -> float:
    try:
        return float(_as_str(value))
    except (TypeError, ValueError):
        return 0.0
