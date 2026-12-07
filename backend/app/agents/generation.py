"""Shared SSE generation orchestration for research and copywriting."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from app.common.errors import (
    AppError,
    RateLimited,
    ServiceUnavailable,
    UpstreamError,
    UpstreamTimeout,
)
from app.common.lease import lease_fields
from app.common.principal import Principal
from app.common.sse import encode_sse
from app.core.clock import Clock
from app.core.config import Settings
from app.data_layer.service import DataLayerService
from app.llm.base import LLMClient, ModelInfo, PreparedGeneration
from app.llm.registry import ModelRegistry

logger = logging.getLogger(__name__)

QueueItem = tuple[str, dict[str, Any]] | None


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


@dataclass
class GenerationSlot:
    redis: Redis
    key: str
    _released: bool = False

    async def release(self) -> None:
        if self._released:
            return
        self._released = True
        try:
            remaining = await self.redis.decr(self.key)
            if remaining <= 0:
                await self.redis.delete(self.key)
        except Exception:  # pragma: no cover - defensive
            logger.warning("failed to release generation slot", exc_info=True)


async def acquire_generation_slots(
    redis: Redis, *, key: str, limit: int, count: int
) -> list[GenerationSlot]:
    """Reserve ``count`` slots atomically and return independent leases.

    A single ``INCRBY`` makes aggregate starts all-or-nothing: either every
    child gets a slot or none of them starts. Each returned slot releases one
    unit, so a fast child cannot free the whole reservation early.
    """
    if count < 1:
        return []
    total = await redis.incrby(key, count)
    await redis.expire(key, 3600)
    if total > limit:
        await redis.decrby(key, count)
        raise RateLimited(
            "Too many concurrent generations",
            details={
                "required": count,
                "active": max(0, total - count),
                "limit": limit,
            },
            headers={"Retry-After": "30"},
        )
    return [GenerationSlot(redis=redis, key=key) for _ in range(count)]


async def acquire_generation_slot(redis: Redis, *, key: str, limit: int) -> GenerationSlot:
    """Increment a Redis counter and return a release-once slot."""
    slots = await acquire_generation_slots(redis, key=key, limit=limit, count=1)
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
    ) -> None:
        self.settings = settings
        self.redis = redis
        self.data_layer = data_layer
        self.registry = registry
        self.llm_client = llm_client
        self.clock = clock
        self._tasks: set[asyncio.Task[None]] = set()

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
            key=f"gen:active:{principal.user_id}",
            limit=self.settings.generation_max_concurrent,
        )

    async def acquire_slots(self, principal: Principal, count: int) -> list[GenerationSlot]:
        return await acquire_generation_slots(
            self.redis,
            key=f"gen:active:{principal.user_id}",
            limit=self.settings.generation_max_concurrent,
            count=count,
        )

    async def create_task(
        self,
        principal: Principal,
        spec: GenerationSpec,
        model: ModelInfo,
        trace_id: str | None,
    ) -> dict[str, Any]:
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
        llm = self.require_llm()
        task_id = str(task["id"])
        task_uuid = UUID(task_id)
        queue: asyncio.Queue[QueueItem] = asyncio.Queue()
        state = {"consumer_closed": False}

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
                    if not state["consumer_closed"]:
                        await queue.put(("token", {"delta": delta, "index": index}))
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
                    },
                    trace_id=trace_id,
                )
                if not state["consumer_closed"]:
                    await queue.put(
                        (
                            "done",
                            {
                                "task_id": task_id,
                                "result_id": result_id,
                                "finish_reason": "stop",
                                "search_degraded": prepared.degraded,
                                "retrieval_degraded": prepared.retrieval_degraded,
                                "search_cache_hit": prepared.search_cache_hit,
                            },
                        )
                    )
            except asyncio.CancelledError:
                await self._update_task(
                    task_uuid,
                    principal.tenant_id,
                    principal.user_id,
                    status="failed",
                    result={"error": "cancelled", "message": "Generation cancelled"},
                    trace_id=trace_id,
                )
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
                if not state["consumer_closed"]:
                    await queue.put(
                        (
                            "error",
                            {
                                "code": exc.code,
                                "message": exc.message,
                                "retryable": isinstance(
                                    exc, (UpstreamError, UpstreamTimeout, RateLimited)
                                ),
                            },
                        )
                    )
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
                if not state["consumer_closed"]:
                    await queue.put(
                        (
                            "error",
                            {
                                "code": "internal_error",
                                "message": "Generation failed",
                                "retryable": False,
                            },
                        )
                    )
            finally:
                await slot.release()
                if not state["consumer_closed"]:
                    await queue.put(None)

        producer_task = asyncio.create_task(producer())
        self._tasks.add(producer_task)
        producer_task.add_done_callback(self._tasks.discard)

        yield encode_sse("meta", {"task_id": task_id, "model": model.alias, "type": spec.intent})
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
                event, payload = item
                yield encode_sse(event, payload)
                if event in {"done", "error"}:
                    break
        finally:
            # The producer is intentionally not cancelled: a disconnected client
            # must not abort work that will be persisted for later retrieval.
            state["consumer_closed"] = True

    async def wait_idle(self) -> None:
        """Wait for all in-flight producer tasks (used by tests and shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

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
