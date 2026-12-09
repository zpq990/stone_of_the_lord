"""Shared SSE generation orchestration for research and copywriting."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from redis.asyncio import Redis
from redis.exceptions import WatchError

from app.common import metrics
from app.common.cancellation import CancellationStore
from app.common.errors import (
    AppError,
    RateLimited,
    ServiceUnavailable,
    UpstreamError,
    UpstreamTimeout,
)
from app.common.lease import lease_fields
from app.common.principal import Principal
from app.common.redis_errors import REDIS_IO_ERRORS
from app.common.shutdown import cancel_tasks
from app.common.sse import encode_sse
from app.common.task_stream import TaskStreamStore
from app.core.clock import Clock
from app.core.config import Settings
from app.data_layer.service import DataLayerService
from app.llm.base import LLMClient, ModelInfo, PreparedGeneration
from app.llm.registry import ModelRegistry

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class QueuedEvent:
    event: str
    data: dict[str, Any]
    event_id: str | None = None


QueueItem = QueuedEvent | None


async def close_stream(stream: AsyncIterator[str]) -> None:
    """Close an async iterator when it supports ``aclose`` (async generators do)."""
    aclose = getattr(stream, "aclose", None)
    if aclose is None:
        return
    try:
        await aclose()
    except Exception:  # pragma: no cover - best effort cleanup
        logger.debug("failed to close stream", exc_info=True)


async def prime_stream(stream: AsyncIterator[str]) -> AsyncIterator[str]:
    """Consume the first frame so the producer starts, then replay it.

    ``GenerationRunner.stream`` starts its producer on the first iteration. If a
    client disconnects before that happens, the generation task and its slot
    would be created but never run. Priming before returning the stream makes
    the producer unconditional.
    """
    first = await anext(stream)

    async def replay() -> AsyncIterator[str]:
        try:
            yield first
            async for chunk in stream:
                yield chunk
        finally:
            await close_stream(stream)

    return replay()


_SLOT_ACQUIRE_ATTEMPTS = 8


def generation_slot_key(user_id: UUID) -> str:
    return f"gen:slots:v2:{user_id}"


def video_slot_key(user_id: UUID) -> str:
    return f"video:slots:v2:{user_id}"


@dataclass
class GenerationSlot:
    redis: Redis
    key: str
    member: str
    heartbeat: SlotLeaseHeartbeat | None = None
    resource: str = "generation"
    _released: bool = False

    async def release(self) -> None:
        if self._released:
            return
        self._released = True
        metrics.SLOT_LEASES_ACTIVE.labels(resource=self.resource).dec()
        if self.heartbeat is not None:
            self.heartbeat.unregister(self)
        try:
            await self.redis.zrem(self.key, self.member)
        except Exception:  # pragma: no cover - defensive
            logger.warning("failed to release generation slot", exc_info=True)


class SlotLeaseHeartbeat:
    """Renew Redis concurrency-slot leases owned by this process."""

    def __init__(
        self,
        redis: Redis,
        *,
        ttl_seconds: int,
        interval_seconds: int,
    ) -> None:
        self.redis = redis
        self.ttl_seconds = ttl_seconds
        self.interval_seconds = interval_seconds
        self._slots: dict[str, GenerationSlot] = {}
        self._task: asyncio.Task[None] | None = None

    def register(self, slot: GenerationSlot) -> None:
        self._slots[slot.member] = slot

    def unregister(self, slot: GenerationSlot) -> None:
        self._slots.pop(slot.member, None)

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="slot-lease-heartbeat")

    async def close(self) -> None:
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            try:
                await self.beat()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("slot lease heartbeat failed", exc_info=True)
                metrics.SLOT_HEARTBEAT_FAILURES.inc()
            await asyncio.sleep(self.interval_seconds)

    async def beat(self) -> int:
        started = time.monotonic()
        slots = list(self._slots.values())
        if not slots:
            metrics.SLOT_HEARTBEAT_DURATION.observe(time.monotonic() - started)
            return 0
        try:
            seconds, micros = await self.redis.time()
            expires_at = float(seconds) + float(micros) / 1_000_000 + self.ttl_seconds
            async with self.redis.pipeline(transaction=False) as pipe:
                for slot in slots:
                    pipe.zadd(slot.key, {slot.member: expires_at}, xx=True)
                    pipe.pexpire(slot.key, self.ttl_seconds * 2000)
                await pipe.execute()
        finally:
            metrics.SLOT_HEARTBEAT_DURATION.observe(time.monotonic() - started)
        metrics.SLOT_HEARTBEAT_LAST_SUCCESS.set(time.time())
        return len(slots)


async def acquire_generation_slots(
    redis: Redis,
    *,
    key: str,
    limit: int,
    count: int,
    ttl_seconds: int = 90,
    heartbeat: SlotLeaseHeartbeat | None = None,
    resource: str = "generation",
    timeout_seconds: float | None = None,
) -> list[GenerationSlot]:
    """Reserve ``count`` leased slots atomically.

    Slots are members of a per-user ZSET scored by expiry time. Expired members
    are purged before counting, so crashed workers are reclaimed after one TTL.
    """
    if count < 1:
        return []
    members = [uuid4().hex for _ in range(count)]

    async def _attempt() -> list[Any]:
        async with redis.pipeline(transaction=True) as pipe:
            await pipe.watch(key)
            seconds, micros = await pipe.time()
            now = float(seconds) + float(micros) / 1_000_000
            await pipe.zremrangebyscore(key, "-inf", now)
            active = int(await pipe.zcard(key))
            if active + count > limit:
                await pipe.unwatch()  # type: ignore[no-untyped-call]
                metrics.SLOT_ACQUIRE.labels(resource=resource, result="limited").inc()
                raise RateLimited(
                    "Too many concurrent generations",
                    details={
                        "required": count,
                        "active": active,
                        "limit": limit,
                    },
                    headers={"Retry-After": "30"},
                )
            pipe.multi()  # type: ignore[no-untyped-call]
            pipe.zadd(
                key,
                {member: now + ttl_seconds for member in members},
            )
            pipe.pexpire(key, ttl_seconds * 2000)
            return await pipe.execute()

    for attempt in range(_SLOT_ACQUIRE_ATTEMPTS):
        try:
            if timeout_seconds is not None:
                result = await asyncio.wait_for(_attempt(), timeout=timeout_seconds)
            else:
                result = await _attempt()
            if result is not None:
                break
        except WatchError:
            await asyncio.sleep(0.01 * (attempt + 1))
            continue
        except REDIS_IO_ERRORS:
            metrics.SLOT_ACQUIRE.labels(resource=resource, result="unavailable").inc()
            metrics.REDIS_DEGRADED.labels(component="slots", op="acquire").inc()
            raise ServiceUnavailable(
                "Concurrency slot service is unavailable",
                code="slot_unavailable",
                details={"retryable": True},
                headers={"Retry-After": "1"},
            ) from None
    else:
        metrics.SLOT_ACQUIRE.labels(resource=resource, result="contention").inc()
        raise ServiceUnavailable(
            "Concurrency slot is busy; retry",
            details={"reason": "slot_contention"},
        )

    slots = [
        GenerationSlot(
            redis=redis,
            key=key,
            member=member,
            heartbeat=heartbeat,
            resource=resource,
        )
        for member in members
    ]
    metrics.SLOT_ACQUIRE.labels(resource=resource, result="acquired").inc()
    metrics.SLOT_LEASES_ACTIVE.labels(resource=resource).inc(count)
    if heartbeat is not None:
        for slot in slots:
            heartbeat.register(slot)
    return slots


async def acquire_generation_slot(
    redis: Redis,
    *,
    key: str,
    limit: int,
    ttl_seconds: int = 90,
    heartbeat: SlotLeaseHeartbeat | None = None,
    resource: str = "generation",
    timeout_seconds: float | None = None,
) -> GenerationSlot:
    """Reserve one leased slot and return a release-once handle."""
    slots = await acquire_generation_slots(
        redis,
        key=key,
        limit=limit,
        count=1,
        ttl_seconds=ttl_seconds,
        heartbeat=heartbeat,
        resource=resource,
        timeout_seconds=timeout_seconds,
    )
    return slots[0]


@dataclass(frozen=True)
class GenerationSpec:
    intent: str
    task_input: dict[str, Any]
    prepare: Callable[[], Awaitable[PreparedGeneration]]
    persist: Callable[[str, PreparedGeneration], Awaitable[dict[str, Any]]]


class GenerationRunner:
    def __init__(
        self,
        *,
        settings: Settings,
        redis: Redis,
        data_layer: DataLayerService,
        registry: ModelRegistry,
        llm_client: LLMClient | None,
        clock: Clock,
        task_stream: TaskStreamStore,
        slot_heartbeat: SlotLeaseHeartbeat | None = None,
    ) -> None:
        self.settings = settings
        self.redis = redis
        self.data_layer = data_layer
        self.registry = registry
        self.llm_client = llm_client
        self.clock = clock
        self.task_stream = task_stream
        self.cancellation = CancellationStore(
            redis,
            ttl_seconds=settings.cancellation_ttl_seconds,
            timeout_seconds=settings.redis_operation_timeout_seconds,
        )
        self.slot_heartbeat = slot_heartbeat
        self._tasks: set[asyncio.Task[None]] = set()
        self._shutting_down = False

    @property
    def available(self) -> bool:
        return self.llm_client is not None

    def require_llm(self) -> LLMClient:
        if self.llm_client is None:
            raise ServiceUnavailable(
                "LLM is not configured; set OPENCODE_API_KEY or STONE_LLM_PROVIDER=mock"
            )
        return self.llm_client

    def resolve_model(self, intent: str, alias: str | None) -> ModelInfo:
        if alias is not None:
            return self.registry.resolve(alias)
        return self.registry.default_for(intent)

    async def acquire_slot(self, principal: Principal) -> GenerationSlot:
        return await acquire_generation_slot(
            self.redis,
            key=generation_slot_key(principal.user_id),
            limit=self.settings.generation_max_concurrent,
            ttl_seconds=self.settings.slot_lease_ttl_seconds,
            heartbeat=self.slot_heartbeat,
            timeout_seconds=self.settings.redis_operation_timeout_seconds,
        )

    async def acquire_slots(self, principal: Principal, count: int) -> list[GenerationSlot]:
        return await acquire_generation_slots(
            self.redis,
            key=generation_slot_key(principal.user_id),
            limit=self.settings.generation_max_concurrent,
            count=count,
            ttl_seconds=self.settings.slot_lease_ttl_seconds,
            heartbeat=self.slot_heartbeat,
            timeout_seconds=self.settings.redis_operation_timeout_seconds,
        )

    async def create_task(
        self,
        principal: Principal,
        spec: GenerationSpec,
        model: ModelInfo,
        trace_id: str | None,
    ) -> dict[str, Any]:
        if self._shutting_down:
            raise ServiceUnavailable(
                "Application is shutting down",
                details={"reason": "shutting_down"},
            )
        task_input = {**spec.task_input, "model": model.alias}
        return await self.data_layer.create(
            "agent_task",
            principal.tenant_id,
            principal.user_id,
            {
                "type": spec.intent,
                "input": task_input,
                "status": "running",
                "trace_id": trace_id,
                **lease_fields(
                    owner_id=self.settings.instance_id,
                    ttl_seconds=self.settings.task_lease_ttl_seconds,
                    now=self.clock.now(),
                ),
            },
            trace_id=trace_id,
            allow_system_fields=True,
        )

    async def stream(
        self,
        spec: GenerationSpec,
        principal: Principal,
        model: ModelInfo,
        task: dict[str, Any],
        slot: GenerationSlot,
        trace_id: str | None,
    ) -> AsyncIterator[str]:
        if self._shutting_down:
            await slot.release()
            raise ServiceUnavailable(
                "Application is shutting down",
                details={"reason": "shutting_down"},
            )
        llm = self.require_llm()
        task_id = str(task["id"])
        task_uuid = UUID(task_id)
        queue: asyncio.Queue[QueueItem] = asyncio.Queue()
        state = {"consumer_closed": False, "stream_warning": False}

        async def publish(
            event: str,
            payload: dict[str, Any],
            *,
            refresh_ttl: bool = False,
        ) -> str | None:
            try:
                return await self.task_stream.append(
                    task_id,
                    event,
                    payload,
                    refresh_ttl=refresh_ttl,
                )
            except Exception:
                if not state["stream_warning"]:
                    state["stream_warning"] = True
                    logger.warning(
                        "failed to persist task stream events",
                        extra={"task_id": task_id},
                        exc_info=True,
                    )
                return None

        async def producer() -> None:
            try:
                prepared = await spec.prepare()
                parts: list[str] = []
                index = 0
                async for delta in llm.stream_chat(
                    prepared.messages,
                    model=model,
                    temperature=self.settings.llm_temperature,
                    max_tokens=self.settings.llm_max_tokens,
                ):
                    parts.append(delta)
                    payload = {"delta": delta, "index": index}
                    event_id = await publish(
                        "token",
                        payload,
                        refresh_ttl=index > 0 and index % 500 == 0,
                    )
                    if not state["consumer_closed"]:
                        await queue.put(QueuedEvent("token", payload, event_id))
                    index += 1

                text = "".join(parts)
                result = await spec.persist(text, prepared)
                result_id = str(result["id"])
                await self._update_task(
                    task_uuid,
                    principal.tenant_id,
                    principal.user_id,
                    status="completed",
                    result={
                        "resultId": result_id,
                        "model": model.alias,
                        "searchCacheHit": prepared.search_cache_hit,
                        "deepFallback": prepared.deep_fallback,
                    },
                    trace_id=trace_id,
                )
                done_payload = {
                    "task_id": task_id,
                    "result_id": result_id,
                    "finish_reason": "stop",
                    "search_degraded": prepared.degraded,
                    "retrieval_degraded": prepared.retrieval_degraded,
                    "search_cache_hit": prepared.search_cache_hit,
                    "deep_fallback": prepared.deep_fallback,
                }
                done_id = await publish("done", done_payload, refresh_ttl=True)
                if not state["consumer_closed"]:
                    await queue.put(QueuedEvent("done", done_payload, done_id))
            except asyncio.CancelledError:
                await self._update_task(
                    task_uuid,
                    principal.tenant_id,
                    principal.user_id,
                    status="failed",
                    result={"error": "cancelled", "message": "Generation cancelled"},
                    trace_id=trace_id,
                )
                error_payload = {
                    "code": "cancelled",
                    "message": "Generation cancelled",
                    "retryable": False,
                }
                error_id = await publish(
                    "error",
                    error_payload,
                    refresh_ttl=True,
                )
                if not state["consumer_closed"]:
                    await queue.put(QueuedEvent("error", error_payload, error_id))
                raise
            except AppError as exc:
                await self._fail(
                    task_uuid,
                    principal.tenant_id,
                    principal.user_id,
                    exc.code,
                    exc.message,
                    trace_id,
                )
                error_payload = {
                    "code": exc.code,
                    "message": exc.message,
                    "retryable": isinstance(exc, (UpstreamError, UpstreamTimeout, RateLimited)),
                }
                error_id = await publish("error", error_payload, refresh_ttl=True)
                if not state["consumer_closed"]:
                    await queue.put(QueuedEvent("error", error_payload, error_id))
            except Exception:
                logger.exception("generation failed", extra={"task_id": task_id})
                await self._fail(
                    task_uuid,
                    principal.tenant_id,
                    principal.user_id,
                    "internal_error",
                    "Generation failed",
                    trace_id,
                )
                error_payload = {
                    "code": "internal_error",
                    "message": "Generation failed",
                    "retryable": False,
                }
                error_id = await publish("error", error_payload, refresh_ttl=True)
                if not state["consumer_closed"]:
                    await queue.put(QueuedEvent("error", error_payload, error_id))
            finally:
                await slot.release()
                if not state["consumer_closed"]:
                    await queue.put(None)

        meta_payload = {"task_id": task_id, "model": model.alias, "type": spec.intent}
        meta_id = await publish("meta", meta_payload, refresh_ttl=True)
        producer_task = asyncio.create_task(producer())
        self._tasks.add(producer_task)
        producer_task.add_done_callback(self._tasks.discard)
        watcher_task = asyncio.create_task(
            self._watch_cancel(task_uuid, spec.intent, producer_task)
        )
        self._tasks.add(watcher_task)
        watcher_task.add_done_callback(self._tasks.discard)

        yield encode_sse("meta", meta_payload, event_id=meta_id)
        try:
            while True:
                try:
                    item = await asyncio.wait_for(
                        queue.get(), timeout=self.settings.sse_ping_seconds
                    )
                except TimeoutError:
                    yield encode_sse("ping", {})
                    continue
                if item is None:
                    break
                yield encode_sse(item.event, item.data, event_id=item.event_id)
                if item.event in {"done", "error"}:
                    break
        finally:
            # The producer is intentionally not cancelled: a disconnected client
            # must not abort work that will be persisted for later retrieval.
            state["consumer_closed"] = True

    def begin_shutdown(self) -> None:
        """Stop accepting new producers before draining existing ones."""
        self._shutting_down = True

    async def _watch_cancel(
        self,
        task_id: UUID,
        task_type: str,
        target: asyncio.Task[None],
    ) -> None:
        """Cancel the local producer when another worker requests it."""
        wake = asyncio.Event()
        target.add_done_callback(lambda _: wake.set())
        warned = False
        while not target.done():
            try:
                requested = await self.cancellation.requested(task_id)
            except Exception:
                if not warned:
                    warned = True
                    logger.warning(
                        "failed to read generation cancellation signal",
                        extra={"task_id": str(task_id)},
                        exc_info=True,
                    )
                requested = False

            if requested:
                metrics.TASK_CANCEL_OBSERVED.labels(type=task_type).inc()
                try:
                    await self.cancellation.clear(task_id)
                except Exception:
                    logger.warning(
                        "failed to clear generation cancellation signal",
                        extra={"task_id": str(task_id)},
                        exc_info=True,
                    )
                if not target.done():
                    target.cancel()
                return

            try:
                await asyncio.wait_for(
                    wake.wait(),
                    timeout=self.settings.cancellation_poll_seconds,
                )
            except TimeoutError:
                pass

    async def wait_idle(self, *, timeout_seconds: float | None = None) -> bool:
        """Wait for in-flight producer tasks.

        With ``timeout_seconds`` this returns whether all tasks finished; it
        does not cancel them (``shutdown`` does that).
        """
        if timeout_seconds is None:
            while self._tasks:
                await asyncio.gather(*list(self._tasks), return_exceptions=True)
            return True
        tasks = set(self._tasks)
        if not tasks:
            return True
        _, pending = await asyncio.wait(tasks, timeout=max(0.0, timeout_seconds))
        return not pending

    async def shutdown(self, *, timeout_seconds: float | None = None) -> None:
        self.begin_shutdown()
        tasks = set(self._tasks)
        await cancel_tasks("generation runner", tasks, timeout_seconds)
        self._tasks.clear()

    async def _update_task(
        self,
        task_id: UUID,
        tenant_id: UUID,
        user_id: UUID,
        *,
        status: str,
        result: dict[str, Any],
        trace_id: str | None,
    ) -> None:
        try:
            await self.data_layer.update(
                "agent_task",
                task_id,
                tenant_id,
                user_id,
                {"status": status, "result": result},
                version=None,
                trace_id=trace_id,
                expected={
                    "owner_id": self.settings.instance_id,
                    "status": ("queued", "running"),
                },
            )
        except Exception:  # pragma: no cover - defensive
            logger.warning("failed to update agent_task", exc_info=True)

    async def _fail(
        self,
        task_id: UUID,
        tenant_id: UUID,
        user_id: UUID,
        code: str,
        message: str,
        trace_id: str | None,
    ) -> None:
        await self._update_task(
            task_id,
            tenant_id,
            user_id,
            status="failed",
            result={"error": code, "message": message},
            trace_id=trace_id,
        )
