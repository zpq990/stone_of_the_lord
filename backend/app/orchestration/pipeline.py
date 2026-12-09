"""Gateway pipeline: route one intent to sync/stream/async execution."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from pydantic import ValidationError as PydanticValidationError

from app.agents.copywriting.schemas import CopywritingRequest
from app.agents.copywriting.service import CopywritingService
from app.agents.generation import (
    GenerationRunner,
    GenerationSlot,
    close_stream,
    prime_stream,
)
from app.agents.research.schemas import ResearchRequest
from app.agents.research.service import ResearchService
from app.agents.video.runner import VideoJobRunner
from app.agents.video.schemas import VideoJobCreate
from app.agents.video.service import VideoService
from app.common import metrics
from app.common.aggregate_stream import AggregateStreamRegistry
from app.common.casing import camelize
from app.common.errors import (
    AppError,
    Forbidden,
    ServiceUnavailable,
    UpstreamError,
    UpstreamTimeout,
    ValidationError,
)
from app.common.pagination import PageParams
from app.common.principal import Principal
from app.common.shutdown import cancel_tasks
from app.common.sse import parse_sse_frame
from app.common.task_stream import TaskStreamStore
from app.core.config import Settings
from app.data_layer.registry import FilterSet
from app.data_layer.service import DataLayerService
from app.gateway.multi_intent import split_multi_intent_inputs
from app.gateway.rules import INTENTS, GatewayRouter, RouteDecision
from app.orchestration.aggregate import (
    STREAMABLE_INTENTS,
    AggregateChild,
    AggregateStreamRelay,
    aggregate_meta,
    merge_streams,
    validate_intents,
)
from app.orchestration.breaker import Breaker, build_breaker
from app.orchestration.run_schemas import OrchestrationRunCreate
from app.orchestration.run_service import OrchestrationService
from app.orchestration.schemas import DispatchRequest
from app.retrieval.service import RetrievalService
from app.tools.search.tool import SearchTool

if TYPE_CHECKING:
    from redis.asyncio import Redis

logger = logging.getLogger(__name__)

RESEARCH_SCOPE = "research:rw"
COPYWRITING_SCOPE = "copywriting:rw"
SALES_SCOPE = "sales:rw"
VIDEO_SCOPE = "video:rw"
QUERY_SCOPES = (RESEARCH_SCOPE, COPYWRITING_SCOPE, SALES_SCOPE)

_STREAMABLE = STREAMABLE_INTENTS
_SYNC_ONLY = frozenset({"query", "sales", "general"})
_ASYNC_ONLY = frozenset({"video", "orchestration"})
_EXECUTABLE = frozenset({"research", "copywriting", "query"})
_UPSTREAM_FAILURE_CODES = frozenset({"upstream_error", "upstream_timeout"})

SALES_LINKS: dict[str, dict[str, str]] = {
    "cards": {
        "method": "POST",
        "path": "/api/v1/agents/sales/cards",
        "requiredScope": SALES_SCOPE,
    },
    "visits": {
        "method": "POST",
        "path": "/api/v1/agents/sales/visits",
        "requiredScope": SALES_SCOPE,
    },
    "records": {
        "method": "POST",
        "path": "/api/v1/agents/sales/records",
        "requiredScope": SALES_SCOPE,
    },
}


@dataclass
class DispatchOutcome:
    intent: str
    layer: str
    mode: str
    agent: str
    status: str
    status_code: int = 200
    body: dict[str, Any] | None = None
    stream: AsyncIterator[str] | None = None
    headers: dict[str, str] = field(default_factory=dict)
    task_id: str | None = None


CompleteCallback = Callable[[DispatchOutcome], Awaitable[None]]


def _pydantic_details(exc: PydanticValidationError) -> list[dict[str, str]]:
    details: list[dict[str, str]] = []
    for error in exc.errors():
        location = [str(part) for part in error.get("loc", ())]
        details.append(
            {
                "field": ".".join(location) or "payload",
                "message": str(error.get("msg", "invalid value")),
            }
        )
    return details


class GatewayPipeline:
    """Single-intent dispatcher shared by all gateway clients.

    Dependencies are passed per request so the pipeline stays aligned with the
    application state (tests replace the data layer, runner and providers).
    """

    def __init__(
        self,
        *,
        settings: Settings,
        router: GatewayRouter,
        redis: Redis | None = None,
        task_stream: TaskStreamStore | None = None,
    ) -> None:
        self.settings = settings
        self.router = router
        self.redis = redis
        if task_stream is None and redis is not None:
            task_stream = TaskStreamStore(
                redis,
                ttl_seconds=settings.task_stream_ttl_seconds,
                max_events=settings.task_stream_max_events,
                timeout_seconds=settings.redis_operation_timeout_seconds,
            )
        self.task_stream = task_stream
        self.breakers: dict[str, Breaker] = {}
        self._background: set[asyncio.Task[None]] = set()

    def breaker_for(self, intent: str) -> Breaker:
        breaker = self.breakers.get(intent)
        if breaker is None:
            breaker = build_breaker(settings=self.settings, intent=intent, redis=self.redis)
            self.breakers[intent] = breaker
        return breaker

    async def dispatch(
        self,
        request: DispatchRequest,
        principal: Principal,
        trace_id: str | None,
        *,
        data_layer: DataLayerService,
        runner: GenerationRunner,
        search: SearchTool,
        retrieval: RetrievalService | None,
        video_runner: VideoJobRunner | None = None,
        orchestration_service: OrchestrationService | None = None,
        on_complete: CompleteCallback | None = None,
    ) -> DispatchOutcome:
        if request.intents is not None and request.response_mode != "aggregate":
            raise ValidationError(
                "intents is only supported with aggregate response mode",
                details={"responseMode": request.response_mode},
            )
        if request.response_mode == "aggregate":
            started = time.monotonic()
            result = "ok"
            try:
                return await self._dispatch_aggregate(
                    request=request,
                    principal=principal,
                    trace_id=trace_id,
                    data_layer=data_layer,
                    runner=runner,
                    search=search,
                    retrieval=retrieval,
                    on_complete=on_complete,
                )
            except BaseException:
                result = "error"
                raise
            finally:
                metrics.GATEWAY_REQUESTS.labels(
                    intent="aggregate",
                    layer="aggregate",
                    mode="aggregate",
                    result=result,
                ).inc()
                metrics.GATEWAY_REQUEST_DURATION.labels(
                    intent="aggregate", mode="aggregate"
                ).observe(time.monotonic() - started)

        decision = await self._decide(request)
        mode = self._resolve_mode(decision.intent, request.response_mode)
        started = time.monotonic()
        result = "ok"
        try:
            breaker = self.breaker_for(decision.intent)
            if decision.intent in _EXECUTABLE:
                allowed, retry_after = await breaker.allow()
                if not allowed:
                    metrics.GATEWAY_BREAKER_REJECTED.labels(intent=decision.intent).inc()
                    raise ServiceUnavailable(
                        "Gateway circuit is open for this intent",
                        details={"intent": decision.intent},
                        headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
                    )

            try:
                outcome = await self._run(
                    decision=decision,
                    mode=mode,
                    request=request,
                    principal=principal,
                    trace_id=trace_id,
                    data_layer=data_layer,
                    runner=runner,
                    search=search,
                    retrieval=retrieval,
                    video_runner=video_runner,
                    orchestration_service=orchestration_service,
                    breaker=breaker,
                    on_complete=on_complete,
                )
            except AppError as exc:
                if decision.intent in _EXECUTABLE and isinstance(
                    exc, (UpstreamError, UpstreamTimeout)
                ):
                    await breaker.record_failure()
                raise
            except Exception:
                if decision.intent in _EXECUTABLE:
                    await breaker.record_failure()
                raise

            if decision.intent in _EXECUTABLE:
                if outcome.stream is not None:
                    outcome.stream = self._monitor(outcome.stream, breaker, decision.intent)
                elif outcome.mode != "async" and outcome.status_code < 400:
                    await breaker.record_success()

            if on_complete is not None:
                if outcome.stream is not None:
                    outcome.stream = self._finalize(outcome.stream, outcome, on_complete)
                elif outcome.mode != "async":
                    await on_complete(outcome)
            if outcome.status_code >= 400:
                result = "error"
            return outcome
        except BaseException:
            result = "error"
            raise
        finally:
            metrics.GATEWAY_REQUESTS.labels(
                intent=decision.intent,
                layer=decision.layer,
                mode=mode,
                result=result,
            ).inc()
            metrics.GATEWAY_REQUEST_DURATION.labels(intent=decision.intent, mode=mode).observe(
                time.monotonic() - started
            )

    async def _dispatch_aggregate(
        self,
        *,
        request: DispatchRequest,
        principal: Principal,
        trace_id: str | None,
        data_layer: DataLayerService,
        runner: GenerationRunner,
        search: SearchTool,
        retrieval: RetrievalService | None,
        on_complete: CompleteCallback | None,
    ) -> DispatchOutcome:
        intents = validate_intents(request.intent, request.intents)
        runner.require_llm()

        split = split_multi_intent_inputs(request.input)
        research_dispatch = (
            request if split is None else request.model_copy(update={"input": split["research"]})
        )
        copywriting_dispatch = (
            request if split is None else request.model_copy(update={"input": split["copywriting"]})
        )

        # Validate both payloads before any task or slot is created.
        research_request = (
            self._research_request(research_dispatch) if "research" in intents else None
        )
        copywriting_request = (
            self._copywriting_request(copywriting_dispatch) if "copywriting" in intents else None
        )
        models: dict[str, str] = {}
        for intent in intents:
            self._require_scope(principal, self._scope_for(intent))
            agent_request = research_request if intent == "research" else copywriting_request
            requested_model = agent_request.model if agent_request is not None else None
            models[intent] = runner.resolve_model(intent, requested_model).alias

        slots = await runner.acquire_slots(principal, len(intents))
        breakers: dict[str, Breaker] = {}
        for intent in intents:
            breaker = self.breaker_for(intent)
            allowed, retry_after = await breaker.allow()
            if not allowed:
                metrics.GATEWAY_BREAKER_REJECTED.labels(intent=intent).inc()
                for slot in slots:
                    await slot.release()
                raise ServiceUnavailable(
                    "Gateway circuit is open for this intent",
                    details={"intent": intent},
                    headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
                )
            breakers[intent] = breaker

        children: list[AggregateChild] = []
        first_error: BaseException | None = None
        started = False
        for index, intent in enumerate(intents):
            decision = RouteDecision(
                intent=intent,
                layer="aggregate",
                matched=None,
                confidence=1.0,
            )
            try:
                if intent == "research":
                    outcome = await self._dispatch_research(
                        decision,
                        "stream",
                        research_dispatch,
                        principal,
                        trace_id,
                        data_layer,
                        runner,
                        search,
                        retrieval,
                        breakers[intent],
                        None,
                        slot=slots[index],
                    )
                else:
                    outcome = await self._dispatch_copywriting(
                        decision,
                        "stream",
                        copywriting_dispatch,
                        principal,
                        trace_id,
                        data_layer,
                        runner,
                        search,
                        retrieval,
                        breakers[intent],
                        None,
                        slot=slots[index],
                    )
            except AppError as exc:
                await slots[index].release()
                if isinstance(exc, (UpstreamError, UpstreamTimeout)):
                    await breakers[intent].record_failure()
                children.append(
                    AggregateChild(
                        stream_id=intent,
                        agent=intent,
                        model=models[intent],
                        status="failed",
                        error={
                            "code": exc.code,
                            "message": exc.message,
                            "retryable": isinstance(exc, (UpstreamError, UpstreamTimeout)),
                        },
                    )
                )
                first_error = first_error or exc
                continue
            except Exception as exc:
                await slots[index].release()
                await breakers[intent].record_failure()
                children.append(
                    AggregateChild(
                        stream_id=intent,
                        agent=intent,
                        model=models[intent],
                        status="failed",
                        error={
                            "code": "internal_error",
                            "message": "Agent failed to start",
                            "retryable": False,
                        },
                    )
                )
                first_error = first_error or exc
                continue

            if outcome.stream is None:
                await slots[index].release()
                error = ServiceUnavailable("Agent did not return a stream")
                children.append(
                    AggregateChild(
                        stream_id=intent,
                        agent=intent,
                        model=models[intent],
                        status="failed",
                        error={
                            "code": error.code,
                            "message": error.message,
                            "retryable": False,
                        },
                    )
                )
                first_error = first_error or error
                continue

            started = True
            children.append(
                AggregateChild(
                    stream_id=intent,
                    agent=intent,
                    task_id=outcome.task_id,
                    model=models[intent],
                    stream=self._monitor(outcome.stream, breakers[intent], intent),
                )
            )

        if not started:
            for slot in slots:
                await slot.release()
            if isinstance(first_error, BaseException):
                raise first_error
            raise ServiceUnavailable("No aggregate stream could be started")

        aggregate_id: str | None = None
        registry: AggregateStreamRegistry | None = None
        if self.task_stream is not None:
            candidate = str(uuid4())
            try:
                registry = AggregateStreamRegistry(
                    self.task_stream.redis,
                    ttl_seconds=self.task_stream.ttl_seconds,
                )
                await registry.register(
                    candidate,
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                    intents=intents,
                    meta=aggregate_meta(children, candidate),
                )
                aggregate_id = candidate
            except Exception:
                logger.warning(
                    "aggregate stream registry unavailable; continuing without replay",
                    exc_info=True,
                )
                registry = None
                aggregate_id = None

        merged = merge_streams(
            children,
            ping_seconds=self.settings.sse_ping_seconds,
            aggregate_id=aggregate_id,
        )
        stream: AsyncIterator[str] = merged
        if aggregate_id is not None and registry is not None and self.task_stream is not None:
            relay = AggregateStreamRelay(
                source=merged,
                aggregate_id=aggregate_id,
                store=self.task_stream,
                registry=registry,
                tasks=self._background,
                ping_seconds=self.settings.sse_ping_seconds,
            )
            stream = relay.events()

        aggregate_outcome = DispatchOutcome(
            intent="aggregate",
            layer="aggregate",
            mode="aggregate",
            agent="aggregate",
            status="streaming",
            stream=stream,
        )
        if on_complete is not None:
            aggregate_outcome.stream = self._finalize(stream, aggregate_outcome, on_complete)
        return aggregate_outcome

    @staticmethod
    def _scope_for(intent: str) -> str:
        if intent == "research":
            return RESEARCH_SCOPE
        return COPYWRITING_SCOPE

    async def _decide(self, request: DispatchRequest) -> RouteDecision:
        if request.intent is not None:
            intent = request.intent.strip().lower()
            if intent not in INTENTS:
                raise ValidationError(
                    "Unknown intent",
                    details={"intent": request.intent, "allowed": sorted(INTENTS)},
                )
            return RouteDecision(intent=intent, layer="explicit", matched=None, confidence=1.0)
        return await self.router.route(request.input)

    @staticmethod
    def _resolve_mode(intent: str, requested: str) -> str:
        if intent in _ASYNC_ONLY:
            if requested in {"auto", "async"}:
                return "async"
            raise ValidationError(
                "This intent supports async only",
                details={
                    "intent": intent,
                    "responseMode": requested,
                    "allowed": ["async"],
                },
            )
        if intent in _STREAMABLE:
            if requested in {"auto", "stream"}:
                return "stream"
            if requested == "async":
                return "async"
            raise ValidationError(
                "Generation intents support stream or async only",
                details={
                    "intent": intent,
                    "responseMode": requested,
                    "allowed": ["stream", "async"],
                },
            )
        if intent in _SYNC_ONLY:
            if requested in {"auto", "sync"}:
                return "sync"
            raise ValidationError(
                "This intent supports sync only",
                details={
                    "intent": intent,
                    "responseMode": requested,
                    "allowed": ["sync"],
                },
            )
        return "sync"

    async def _run(
        self,
        *,
        decision: RouteDecision,
        mode: str,
        request: DispatchRequest,
        principal: Principal,
        trace_id: str | None,
        data_layer: DataLayerService,
        runner: GenerationRunner,
        search: SearchTool,
        retrieval: RetrievalService | None,
        video_runner: VideoJobRunner | None,
        orchestration_service: OrchestrationService | None,
        breaker: Breaker,
        on_complete: CompleteCallback | None,
    ) -> DispatchOutcome:
        intent = decision.intent
        if intent == "research":
            return await self._dispatch_research(
                decision,
                mode,
                request,
                principal,
                trace_id,
                data_layer,
                runner,
                search,
                retrieval,
                breaker,
                on_complete,
            )
        if intent == "copywriting":
            return await self._dispatch_copywriting(
                decision,
                mode,
                request,
                principal,
                trace_id,
                data_layer,
                runner,
                search,
                retrieval,
                breaker,
                on_complete,
            )
        if intent == "query":
            return await self._dispatch_query(decision, request, principal, data_layer, retrieval)
        if intent == "sales":
            return self._dispatch_sales(decision, principal)
        if intent == "video":
            return await self._dispatch_video(
                decision,
                request,
                principal,
                trace_id,
                data_layer,
                video_runner,
                on_complete,
            )
        if intent == "orchestration":
            return await self._dispatch_orchestration(
                decision,
                request,
                principal,
                trace_id,
                orchestration_service,
                on_complete,
            )
        return self._dispatch_general(decision)

    async def _dispatch_research(
        self,
        decision: RouteDecision,
        mode: str,
        request: DispatchRequest,
        principal: Principal,
        trace_id: str | None,
        data_layer: DataLayerService,
        runner: GenerationRunner,
        search: SearchTool,
        retrieval: RetrievalService | None,
        breaker: Breaker,
        on_complete: CompleteCallback | None,
        slot: GenerationSlot | None = None,
    ) -> DispatchOutcome:
        self._require_scope(principal, RESEARCH_SCOPE)
        service = ResearchService(
            settings=self.settings,
            data_layer=data_layer,
            search=search,
            runner=runner,
            retrieval=retrieval,
        )
        agent_request = self._research_request(request)
        task_id, raw = await service.create_stream(principal, agent_request, trace_id, slot=slot)
        return await self._generation_outcome(
            decision=decision,
            mode=mode,
            agent="research",
            task_id=task_id,
            raw=raw,
            breaker=breaker,
            on_complete=on_complete,
        )

    async def _dispatch_copywriting(
        self,
        decision: RouteDecision,
        mode: str,
        request: DispatchRequest,
        principal: Principal,
        trace_id: str | None,
        data_layer: DataLayerService,
        runner: GenerationRunner,
        search: SearchTool,
        retrieval: RetrievalService | None,
        breaker: Breaker,
        on_complete: CompleteCallback | None,
        slot: GenerationSlot | None = None,
    ) -> DispatchOutcome:
        self._require_scope(principal, COPYWRITING_SCOPE)
        service = CopywritingService(
            settings=self.settings,
            data_layer=data_layer,
            search=search,
            runner=runner,
            retrieval=retrieval,
        )
        agent_request = self._copywriting_request(request)
        task_id, raw = await service.create_stream(principal, agent_request, trace_id, slot=slot)
        return await self._generation_outcome(
            decision=decision,
            mode=mode,
            agent="copywriting",
            task_id=task_id,
            raw=raw,
            breaker=breaker,
            on_complete=on_complete,
        )

    async def _generation_outcome(
        self,
        *,
        decision: RouteDecision,
        mode: str,
        agent: str,
        task_id: str,
        raw: AsyncIterator[str],
        breaker: Breaker,
        on_complete: CompleteCallback | None,
    ) -> DispatchOutcome:
        stream = await prime_stream(raw)
        if mode == "async":
            outcome = DispatchOutcome(
                intent=decision.intent,
                layer=decision.layer,
                mode="async",
                agent=agent,
                status="accepted",
                status_code=202,
                task_id=task_id,
                body={
                    "taskId": task_id,
                    "status": "running",
                    "statusUrl": f"/api/v1/tasks/{task_id}",
                    "streamUrl": f"/api/v1/stream/{task_id}",
                    "intent": decision.intent,
                    "layer": decision.layer,
                    "agent": agent,
                    "mode": "async",
                },
            )
            self._start_drain(stream, breaker, outcome, on_complete)
            return outcome
        return DispatchOutcome(
            intent=decision.intent,
            layer=decision.layer,
            mode="stream",
            agent=agent,
            status="streaming",
            stream=stream,
            task_id=task_id,
        )

    async def _dispatch_query(
        self,
        decision: RouteDecision,
        request: DispatchRequest,
        principal: Principal,
        data_layer: DataLayerService,
        retrieval: RetrievalService | None,
    ) -> DispatchOutcome:
        if not any(principal.has_scopes((scope,)) for scope in QUERY_SCOPES):
            raise Forbidden(
                "Insufficient scope",
                details={"requiredAny": list(QUERY_SCOPES), "granted": list(principal.scopes)},
            )

        cards: list[dict[str, Any]] = []
        if principal.has_scopes((SALES_SCOPE,)):
            page = await data_layer.list(
                "customer_card",
                principal.tenant_id,
                principal.user_id,
                PageParams(limit=5),
                FilterSet(q=request.input),
            )
            cards = [camelize(item) for item in page.items]

        entity_types: list[str] = []
        if principal.has_scopes((RESEARCH_SCOPE,)):
            entity_types.append("research_report")
        if principal.has_scopes((COPYWRITING_SCOPE,)):
            entity_types.append("copywriting")
        if principal.has_scopes((SALES_SCOPE,)) and principal.has_scopes((VIDEO_SCOPE,)):
            entity_types.append("orchestration_run")

        references: list[dict[str, Any]] = []
        degraded = False
        if entity_types:
            if retrieval is None or not self.settings.retrieval_enabled:
                degraded = True
            else:
                try:
                    result = await asyncio.wait_for(
                        retrieval.search(
                            request.input,
                            tenant_id=principal.tenant_id,
                            user_id=principal.user_id,
                            entity_types=tuple(entity_types),
                            top_k=5,
                            mode="hybrid",
                        ),
                        timeout=self.settings.retrieval_timeout_seconds,
                    )
                    references = [
                        {
                            "title": hit.title,
                            "url": hit.url,
                            "snippet": hit.snippet,
                            "score": hit.score,
                            "source": hit.source,
                            "entity": hit.entity_type,
                        }
                        for hit in result.hits
                    ]
                    degraded = result.degraded
                except Exception:
                    logger.warning("gateway query retrieval failed", exc_info=True)
                    degraded = True

        return DispatchOutcome(
            intent=decision.intent,
            layer=decision.layer,
            mode="sync",
            agent="data",
            status="ok",
            body={
                "intent": decision.intent,
                "layer": decision.layer,
                "mode": "sync",
                "agent": "data",
                "result": {
                    "cards": cards,
                    "references": references,
                    "degraded": degraded,
                },
            },
        )

    def _dispatch_sales(
        self,
        decision: RouteDecision,
        principal: Principal,
    ) -> DispatchOutcome:
        self._require_scope(principal, SALES_SCOPE)
        return DispatchOutcome(
            intent=decision.intent,
            layer=decision.layer,
            mode="sync",
            agent="sales",
            status="needs_structured_request",
            body={
                "intent": decision.intent,
                "layer": decision.layer,
                "mode": "sync",
                "agent": "sales",
                "status": "needs_structured_request",
                "message": "销售写操作请调用结构化端点；网关不会基于自然语言直接写入。",
                "links": SALES_LINKS,
            },
        )

    async def _dispatch_video(
        self,
        decision: RouteDecision,
        request: DispatchRequest,
        principal: Principal,
        trace_id: str | None,
        data_layer: DataLayerService,
        video_runner: VideoJobRunner | None,
        on_complete: CompleteCallback | None,
    ) -> DispatchOutcome:
        self._require_scope(principal, VIDEO_SCOPE)
        if video_runner is None:
            raise ServiceUnavailable(
                "Video agent is not configured",
                details={"intent": "video"},
            )
        service = VideoService(
            settings=self.settings,
            data_layer=data_layer,
            runner=video_runner,
        )
        agent_request = self._video_request(request)
        created = await service.create_job(principal, agent_request, trace_id)
        outcome = DispatchOutcome(
            intent=decision.intent,
            layer=decision.layer,
            mode="async",
            agent="video",
            status="accepted",
            status_code=202,
            body={
                "taskId": str(created.task_id),
                "jobId": str(created.job_id),
                "status": created.status,
                "statusUrl": created.status_url,
                "streamUrl": created.stream_url,
                "jobUrl": created.job_url,
                "intent": decision.intent,
                "layer": decision.layer,
                "agent": "video",
                "mode": "async",
            },
        )
        if on_complete is not None:
            await on_complete(outcome)
        return outcome

    async def _dispatch_orchestration(
        self,
        decision: RouteDecision,
        request: DispatchRequest,
        principal: Principal,
        trace_id: str | None,
        orchestration_service: OrchestrationService | None,
        on_complete: CompleteCallback | None,
    ) -> DispatchOutcome:
        if not principal.has_scopes((SALES_SCOPE, VIDEO_SCOPE)):
            raise Forbidden(
                "Insufficient scope",
                details={
                    "required": [SALES_SCOPE, VIDEO_SCOPE],
                    "granted": list(principal.scopes),
                },
            )
        if orchestration_service is None:
            raise ServiceUnavailable(
                "Orchestration engine is not configured",
                details={"intent": "orchestration"},
            )
        agent_request = self._orchestration_request(request)
        created = await orchestration_service.create_run(principal, agent_request, trace_id)
        outcome = DispatchOutcome(
            intent=decision.intent,
            layer=decision.layer,
            mode="async",
            agent="orchestration",
            status="accepted",
            status_code=202,
            body={
                "taskId": str(created.task_id),
                "runId": str(created.run_id),
                "status": created.status,
                "statusUrl": created.status_url,
                "streamUrl": created.stream_url,
                "runUrl": created.run_url,
                "intent": decision.intent,
                "layer": decision.layer,
                "agent": "orchestration",
                "mode": "async",
            },
        )
        if on_complete is not None:
            await on_complete(outcome)
        return outcome

    def _dispatch_general(self, decision: RouteDecision) -> DispatchOutcome:
        return DispatchOutcome(
            intent=decision.intent,
            layer=decision.layer,
            mode="sync",
            agent="none",
            status="unrouted",
            body={
                "intent": decision.intent,
                "layer": decision.layer,
                "mode": "sync",
                "agent": "none",
                "status": "unrouted",
                "message": "未识别到可执行的 Agent 意图。",
            },
        )

    @staticmethod
    def _require_scope(principal: Principal, scope: str) -> None:
        if not principal.has_scopes((scope,)):
            raise Forbidden(
                "Insufficient scope",
                details={"required": [scope], "granted": list(principal.scopes)},
            )

    def _research_request(self, request: DispatchRequest) -> ResearchRequest:
        payload = request.payload
        try:
            return ResearchRequest(
                topic=payload.get("topic", request.input),
                model=payload.get("model"),
                use_search=payload.get("useSearch", payload.get("use_search", True)),
                depth=payload.get("depth") or "standard",
            )
        except PydanticValidationError as exc:
            raise ValidationError(
                "Invalid research payload",
                details=_pydantic_details(exc),
            ) from exc

    def _copywriting_request(self, request: DispatchRequest) -> CopywritingRequest:
        payload = request.payload
        purpose = payload.get("purpose")
        if not isinstance(purpose, str) or not purpose.strip():
            purpose = request.input[:64]
        try:
            return CopywritingRequest(
                purpose=purpose,
                style=payload.get("style"),
                audience=payload.get("audience"),
                platforms=payload.get("platforms", []),
                model=payload.get("model"),
                use_search=payload.get("useSearch", payload.get("use_search", True)),
            )
        except PydanticValidationError as exc:
            raise ValidationError(
                "Invalid copywriting payload",
                details=_pydantic_details(exc),
            ) from exc

    def _video_request(self, request: DispatchRequest) -> VideoJobCreate:
        payload = request.payload
        try:
            return VideoJobCreate(
                brief=payload.get("brief", request.input),
                image_source=payload.get("imageSource", payload.get("image_source", "library")),
                image_material_ids=payload.get(
                    "imageMaterialIds", payload.get("image_material_ids", [])
                ),
                audio_material_id=payload.get("audioMaterialId", payload.get("audio_material_id")),
                model=payload.get("model"),
                subtitles=payload.get("subtitles", False),
                tts=payload.get("tts", False),
                tts_voice=payload.get("ttsVoice", payload.get("tts_voice")),
                tts_rate=payload.get("ttsRate", payload.get("tts_rate")),
                storyboard=payload.get("storyboard", False),
            )
        except PydanticValidationError as exc:
            raise ValidationError(
                "Invalid video payload",
                details=_pydantic_details(exc),
            ) from exc

    def _orchestration_request(self, request: DispatchRequest) -> OrchestrationRunCreate:
        payload = request.payload
        try:
            return OrchestrationRunCreate(
                brief=payload.get("brief", request.input),
                kind=payload.get("kind", "data_video"),
                customer_card_ids=payload.get(
                    "customerCardIds", payload.get("customer_card_ids", [])
                ),
                visit_record_ids=payload.get("visitRecordIds", payload.get("visit_record_ids")),
                visit_limit_per_customer=payload.get(
                    "visitLimitPerCustomer", payload.get("visit_limit_per_customer", 5)
                ),
                image_source=payload.get("imageSource", payload.get("image_source", "library")),
                image_material_ids=payload.get(
                    "imageMaterialIds", payload.get("image_material_ids", [])
                ),
                audio_material_id=payload.get("audioMaterialId", payload.get("audio_material_id")),
                model=payload.get("model"),
                subtitles=payload.get("subtitles", False),
                tts=payload.get("tts", False),
                tts_voice=payload.get("ttsVoice", payload.get("tts_voice")),
                tts_rate=payload.get("ttsRate", payload.get("tts_rate")),
                storyboard=payload.get("storyboard", False),
            )
        except PydanticValidationError as exc:
            raise ValidationError(
                "Invalid orchestration payload",
                details=_pydantic_details(exc),
            ) from exc

    def _start_drain(
        self,
        stream: AsyncIterator[str],
        breaker: Breaker,
        outcome: DispatchOutcome,
        on_complete: CompleteCallback | None,
    ) -> None:
        async def _drain() -> None:
            monitored = self._monitor(stream, breaker, outcome.intent)
            try:
                async for _ in monitored:
                    pass
            except Exception:
                logger.warning("gateway async drain failed", exc_info=True)
            finally:
                await close_stream(monitored)
                await close_stream(stream)
                if on_complete is not None:
                    try:
                        await on_complete(outcome)
                    except Exception:
                        logger.warning("gateway completion callback failed", exc_info=True)

        task = asyncio.create_task(_drain())
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _finalize(
        self,
        stream: AsyncIterator[str],
        outcome: DispatchOutcome,
        on_complete: CompleteCallback,
    ) -> AsyncIterator[str]:
        try:
            async for chunk in stream:
                yield chunk
        finally:
            await close_stream(stream)
            try:
                await on_complete(outcome)
            except Exception:
                logger.warning("gateway completion callback failed", exc_info=True)

    async def _monitor(
        self,
        stream: AsyncIterator[str],
        breaker: Breaker,
        intent: str,
    ) -> AsyncIterator[str]:
        started = time.monotonic()
        saw_done = False
        saw_error = False
        cancelled = False
        try:
            async for chunk in stream:
                parsed = parse_sse_frame(chunk)
                if parsed is not None:
                    event, _ = parsed
                    saw_done = saw_done or event == "done"
                    saw_error = saw_error or event == "error"
                await self._observe(chunk, breaker)
                yield chunk
        except (asyncio.CancelledError, GeneratorExit):
            cancelled = not (saw_done or saw_error)
            raise
        finally:
            await close_stream(stream)
            if cancelled:
                result = "cancelled"
            elif saw_error:
                result = "error"
            elif saw_done:
                result = "completed"
            else:
                result = "incomplete"
            metrics.GATEWAY_STREAM_TERMINAL.labels(intent=intent, result=result).inc()
            metrics.GATEWAY_STREAM_DURATION.labels(intent=intent).observe(
                time.monotonic() - started
            )

    @staticmethod
    async def _observe(chunk: str, breaker: Breaker) -> None:
        parsed = parse_sse_frame(chunk)
        if parsed is None:
            return
        event, payload = parsed
        if event == "done":
            await breaker.record_success()
        elif event == "error" and str(payload.get("code")) in _UPSTREAM_FAILURE_CODES:
            await breaker.record_failure()

    async def shutdown(self, *, timeout_seconds: float | None = None) -> None:
        tasks = set(self._background)
        await cancel_tasks("gateway pipeline", tasks, timeout_seconds)
        self._background.clear()

    async def wait_background(self) -> None:
        """Wait for background drains (tests and shutdown helpers)."""
        while self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)
