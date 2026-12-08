"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.agents.copywriting.routes import router as copywriting_router
from app.agents.generation import GenerationRunner, SlotLeaseHeartbeat
from app.agents.research.routes import router as research_router
from app.agents.sales.actions.pending import PendingActionStore
from app.agents.sales.actions.planner import SalesActionPlanner
from app.agents.sales.actions.routes import router as sales_actions_router
from app.agents.sales.actions.service import SalesActionService
from app.agents.sales.routes import router as sales_router
from app.agents.sales.service import SalesAgentService
from app.agents.tasks.routes import router as tasks_router
from app.agents.tasks.routes import stream_router as task_stream_router
from app.agents.video.renderer import build_video_renderer
from app.agents.video.routes import router as video_router
from app.agents.video.runner import VideoJobRunner
from app.agents.video.service import VideoService
from app.agents.video.tts import build_tts_provider
from app.auth.routes import apikeys_router
from app.auth.routes import internal_router as auth_internal_router
from app.auth.routes import router as auth_router
from app.auth.service import AuthService
from app.common.errors import AppError, app_error_handler, error_body, get_trace_id
from app.common.http_metrics import HttpMetricsMiddleware
from app.common.idempotency import CachedReplay
from app.common.instance_guard import InstancePresence
from app.common.metrics import (
    TASK_RECONCILE_FAILURES,
    metrics_content_type,
    register_db_pool,
    render_metrics,
    set_instance_info,
)
from app.common.shutdown import ShutdownBudget, wait_bounded
from app.common.task_stream import TaskStreamStore
from app.common.tracing import TraceMiddleware
from app.core.clock import SystemClock
from app.core.config import Settings, get_settings
from app.core.keys import load_keys
from app.core.logging import configure_logging
from app.data_layer.files_routes import router as files_router
from app.data_layer.generation_maintenance import reconcile_stale_generation_tasks
from app.data_layer.leases import TaskLeaseHeartbeat
from app.data_layer.orchestration_maintenance import reconcile_stale_orchestration_runs
from app.data_layer.routes import router as data_router
from app.data_layer.service import DataLayerService
from app.data_layer.storage import build_storage
from app.data_layer.storage.minio_backend import MinioStorage
from app.data_layer.task_maintenance import reconciliation_lock, task_reconcile_loop
from app.data_layer.video_maintenance import reconcile_stale_video_jobs
from app.db.session import create_engine, create_session_factory
from app.db.uow import uow_factory_from_session_factory
from app.embeddings.factory import build_embedding_provider
from app.gateway.classifier import LLMGatewayClassifier
from app.gateway.routes import router as gateway_router
from app.gateway.rules import GatewayRouter, RuleRouter
from app.llm.factory import build_llm_client, build_model_registry
from app.llm.routes import router as models_router
from app.messaging.events import Event
from app.messaging.factory import build_event_bus
from app.orchestration.pipeline import GatewayPipeline
from app.orchestration.routes import router as orchestration_router
from app.orchestration.run_routes import router as orchestration_run_router
from app.orchestration.run_runner import OrchestrationRunner
from app.orchestration.run_service import OrchestrationService
from app.retrieval.index import VectorIndexService
from app.retrieval.routes import router as retrieval_router
from app.retrieval.service import RetrievalService
from app.tools.search.factory import build_search_provider, build_search_tool

logger = logging.getLogger(__name__)

_HTTP_CODE_MAP = {
    401: "invalid_token",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    429: "rate_limited",
}


def _validation_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    details = []
    for error in exc.errors():
        location = [str(part) for part in error.get("loc", ()) if part != "body"]
        details.append(
            {
                "field": ".".join(location) or "body",
                "message": error.get("msg", "invalid value"),
            }
        )
    return details


async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _HTTP_CODE_MAP.get(exc.status_code, f"http_{exc.status_code}")
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(code, message, None, get_trace_id(request)),
        headers=exc.headers or None,
    )


async def _validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content=error_body(
            "validation_error",
            "Request validation failed",
            _validation_details(exc),
            get_trace_id(request),
        ),
    )


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled exception", extra={"trace_id": get_trace_id(request)})
    return JSONResponse(
        status_code=500,
        content=error_body("internal_error", "Internal server error", None, get_trace_id(request)),
    )


async def _cached_replay_handler(request: Request, exc: CachedReplay) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.body)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine: AsyncEngine = create_engine(settings)
        register_db_pool(engine if settings.metrics_enabled else None)
        if settings.metrics_enabled:
            set_instance_info(settings.instance_id)
        session_factory = create_session_factory(engine)
        from redis.asyncio import Redis

        redis = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=settings.redis_operation_timeout_seconds,
        )
        task_stream = TaskStreamStore(
            redis,
            ttl_seconds=settings.task_stream_ttl_seconds,
            max_events=settings.task_stream_max_events,
            timeout_seconds=settings.redis_operation_timeout_seconds,
        )
        storage = build_storage(settings)
        if isinstance(storage, MinioStorage):
            try:
                await storage.ensure_bucket()
            except Exception:  # MinIO may not be up yet; /ready reports it.
                logger.warning("minio bucket check failed at startup", exc_info=True)
        event_bus = build_event_bus(settings)
        clock = SystemClock()
        uow_factory = uow_factory_from_session_factory(session_factory)
        data_layer = DataLayerService(uow_factory, event_bus, clock)
        model_registry = build_model_registry(settings)
        llm_client = build_llm_client(settings)
        search_provider = build_search_provider(settings)
        search_tool = build_search_tool(settings, redis, provider=search_provider)
        embedding_provider = build_embedding_provider(settings)
        vector_index = (
            VectorIndexService(session_factory, embedding_provider)
            if embedding_provider is not None
            else None
        )
        retrieval = (
            RetrievalService(session_factory, embedding_provider, settings)
            if embedding_provider is not None
            else None
        )
        warmup_task: asyncio.Task[None] | None = None
        if embedding_provider is not None and settings.embedding_provider == "fastembed":
            active_provider = embedding_provider

            async def _warmup() -> None:
                try:
                    await active_provider.warmup()
                except Exception:
                    logger.warning("embedding warmup failed", exc_info=True)

            warmup_task = asyncio.create_task(_warmup())
        slot_heartbeat: SlotLeaseHeartbeat | None = None
        if settings.slot_lease_maintenance_enabled:
            slot_heartbeat = SlotLeaseHeartbeat(
                redis,
                ttl_seconds=settings.slot_lease_ttl_seconds,
                interval_seconds=settings.slot_lease_heartbeat_seconds,
            )
            await slot_heartbeat.start()
        instance_guard: InstancePresence | None = None
        if settings.instance_guard_enabled:
            instance_guard = InstancePresence(
                redis,
                instance_id=settings.instance_id,
                ttl_seconds=settings.instance_guard_ttl_seconds,
                interval_seconds=settings.instance_guard_interval_seconds,
            )
            await instance_guard.start()
        generation_runner = GenerationRunner(
            settings=settings,
            redis=redis,
            data_layer=data_layer,
            registry=model_registry,
            llm_client=llm_client,
            clock=clock,
            slot_heartbeat=slot_heartbeat,
            task_stream=task_stream,
        )
        video_renderer = build_video_renderer(settings)
        tts_provider = build_tts_provider(settings)
        video_job_runner = VideoJobRunner(
            settings=settings,
            redis=redis,
            data_layer=data_layer,
            storage=storage,
            registry=model_registry,
            llm_client=llm_client,
            clock=clock,
            renderer=video_renderer,
            tts_provider=tts_provider,
            slot_heartbeat=slot_heartbeat,
        )
        if not video_renderer.available:
            logger.warning("video renderer is unavailable; video job creation will return 503")
        if tts_provider is not None and not tts_provider.available:
            logger.warning("video TTS provider is unavailable; tts jobs will return 503")
        video_service = VideoService(
            settings=settings,
            data_layer=data_layer,
            runner=video_job_runner,
        )
        orchestration_runner = OrchestrationRunner(
            settings=settings,
            data_layer=data_layer,
            video_service=video_service,
        )
        orchestration_service = OrchestrationService(
            settings=settings,
            data_layer=data_layer,
            video_service=video_service,
            runner=orchestration_runner,
        )
        sales_action_service = SalesActionService(
            planner=SalesActionPlanner(
                llm_client=llm_client,
                registry=model_registry,
                timeout_seconds=settings.sales_action_timeout_seconds,
                max_tokens=settings.sales_action_max_tokens,
                confidence_threshold=settings.sales_action_confidence_threshold,
            ),
            pending=PendingActionStore(
                redis,
                settings.sales_action_pending_ttl_seconds,
                timeout_seconds=settings.redis_operation_timeout_seconds,
            ),
            sales=SalesAgentService(data_layer),
        )
        classifier = None
        if settings.gateway_llm_fallback_enabled and llm_client is not None:
            classifier = LLMGatewayClassifier(
                llm_client=llm_client,
                registry=model_registry,
                timeout_seconds=settings.gateway_llm_timeout_seconds,
                max_tokens=settings.gateway_llm_max_tokens,
                model_alias=settings.gateway_llm_model or None,
            )
        gateway_router = GatewayRouter(
            RuleRouter.from_yaml(settings.routing_rules_path),
            classifier=classifier,
            confidence_threshold=settings.gateway_llm_confidence_threshold,
        )
        gateway_pipeline = GatewayPipeline(
            settings=settings,
            router=gateway_router,
            redis=redis,
            task_stream=task_stream,
        )
        try:
            keys = load_keys(settings.jwt_private_key_path, settings.jwt_public_key_path)
            auth_service: AuthService | None = AuthService(
                settings, redis, uow_factory, clock, keys
            )
        except FileNotFoundError:
            auth_service = None
            logger.warning(
                "JWT keys not found; auth endpoints are unavailable. "
                "Run backend/scripts/gen_jwt_keys.py to generate them."
            )

        app.state.settings = settings
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.uow_factory = uow_factory
        app.state.redis = redis
        app.state.task_stream = task_stream
        app.state.storage = storage
        app.state.event_bus = event_bus
        app.state.clock = clock
        app.state.data_layer = data_layer
        app.state.auth_service = auth_service
        app.state.gateway_router = gateway_router
        app.state.gateway_pipeline = gateway_pipeline
        app.state.model_registry = model_registry
        app.state.llm_client = llm_client
        app.state.search_provider = search_provider
        app.state.search_tool = search_tool
        app.state.slot_heartbeat = slot_heartbeat
        app.state.instance_guard = instance_guard
        app.state.generation_runner = generation_runner
        app.state.video_renderer = video_renderer
        app.state.video_job_runner = video_job_runner
        app.state.video_service = video_service
        app.state.orchestration_runner = orchestration_runner
        app.state.orchestration_service = orchestration_service
        app.state.sales_action_service = sales_action_service
        app.state.embedding_provider = embedding_provider
        app.state.vector_index = vector_index
        app.state.retrieval = retrieval

        async def index_event(event: Event) -> None:
            indexer = getattr(app.state, "vector_index", None)
            if indexer is not None:
                await indexer.handle_event(event)

        if vector_index is not None:
            event_bus.subscribe("*", index_event)
        await event_bus.start()

        async def _reconcile_on_startup() -> None:
            if settings.video_reconcile_on_startup:
                try:
                    await reconcile_stale_video_jobs(uow_factory)
                except Exception:
                    TASK_RECONCILE_FAILURES.labels(kind="video").inc()
                    logger.warning("video job reconciliation failed", exc_info=True)
            if settings.orchestration_reconcile_on_startup:
                try:
                    await reconcile_stale_orchestration_runs(uow_factory)
                except Exception:
                    TASK_RECONCILE_FAILURES.labels(kind="orchestration").inc()
                    logger.warning("orchestration reconciliation failed", exc_info=True)
            if settings.generation_reconcile_on_startup:
                try:
                    await reconcile_stale_generation_tasks(uow_factory)
                except Exception:
                    TASK_RECONCILE_FAILURES.labels(kind="generation").inc()
                    logger.warning("generation reconciliation failed", exc_info=True)

        if (
            settings.video_reconcile_on_startup
            or settings.orchestration_reconcile_on_startup
            or settings.generation_reconcile_on_startup
        ):
            try:
                async with AsyncExitStack() as stack:
                    try:
                        acquired = await stack.enter_async_context(reconciliation_lock(engine))
                    except Exception:
                        logger.warning(
                            "startup reconciliation lock unavailable; running unlocked",
                            exc_info=True,
                        )
                        await _reconcile_on_startup()
                    else:
                        if acquired:
                            await _reconcile_on_startup()
                        else:
                            logger.info(
                                "startup reconciliation skipped; another worker holds the lock"
                            )
            except Exception:
                logger.warning("startup reconciliation failed", exc_info=True)

        lease_heartbeat: TaskLeaseHeartbeat | None = None
        reconcile_task: asyncio.Task[None] | None = None
        if settings.task_maintenance_enabled:
            lease_heartbeat = TaskLeaseHeartbeat(
                uow_factory,
                clock,
                owner_id=settings.instance_id,
                ttl_seconds=settings.task_lease_ttl_seconds,
                interval_seconds=settings.task_lease_heartbeat_seconds,
                not_before=clock.now(),
            )
            await lease_heartbeat.start()
            reconcile_task = asyncio.create_task(
                task_reconcile_loop(
                    engine,
                    uow_factory,
                    settings.task_reconcile_interval_seconds,
                ),
                name="task-reconcile-loop",
            )

        try:
            yield
        finally:
            budget = ShutdownBudget(settings.shutdown_timeout_seconds)
            if reconcile_task is not None:
                reconcile_task.cancel()
                await wait_bounded(
                    "task reconcile loop",
                    reconcile_task,
                    min(1.0, budget.remaining()),
                )
            if warmup_task is not None:
                warmup_task.cancel()
                await wait_bounded(
                    "embedding warmup",
                    warmup_task,
                    min(1.0, budget.remaining()),
                )
            await gateway_pipeline.shutdown(timeout_seconds=min(2.0, budget.remaining()))
            await orchestration_runner.shutdown(timeout_seconds=min(2.0, budget.remaining()))
            await video_job_runner.shutdown(timeout_seconds=min(2.0, budget.remaining()))
            generation_runner.begin_shutdown()
            if not await generation_runner.wait_idle(timeout_seconds=budget.remaining() * 0.75):
                await generation_runner.shutdown(timeout_seconds=budget.remaining())
            if slot_heartbeat is not None:
                await wait_bounded(
                    "slot heartbeat",
                    slot_heartbeat.close(),
                    min(1.0, budget.remaining()),
                )
            if lease_heartbeat is not None:
                await wait_bounded(
                    "task lease heartbeat",
                    lease_heartbeat.close(),
                    min(1.0, budget.remaining()),
                )
            if instance_guard is not None:
                await wait_bounded(
                    "instance guard",
                    instance_guard.close(),
                    min(1.0, budget.remaining()),
                )
            await wait_bounded("event bus", event_bus.close(), min(1.0, budget.remaining()))
            await wait_bounded("redis", redis.aclose(), min(1.0, budget.remaining()))
            await wait_bounded("database engine", engine.dispose(), min(1.0, budget.remaining()))
            register_db_pool(None)

    app = FastAPI(
        title="Stone Agent",
        version=settings.app_version,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            settings.trace_header,
            "Retry-After",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
        ],
    )
    if settings.metrics_enabled:
        app.add_middleware(HttpMetricsMiddleware)
    app.add_middleware(TraceMiddleware, header_name=settings.trace_header)

    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(CachedReplay, _cached_replay_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _unhandled_exception_handler)

    app.include_router(auth_router)
    app.include_router(apikeys_router)
    app.include_router(auth_internal_router)
    app.include_router(data_router)
    app.include_router(sales_router)
    app.include_router(sales_actions_router)
    app.include_router(files_router)
    app.include_router(gateway_router)
    app.include_router(orchestration_router)
    app.include_router(models_router)
    app.include_router(research_router)
    app.include_router(copywriting_router)
    app.include_router(video_router)
    app.include_router(orchestration_run_router)
    app.include_router(tasks_router)
    app.include_router(task_stream_router)
    app.include_router(retrieval_router)

    @app.get("/health", tags=["ops"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": settings.app_version}

    if settings.metrics_enabled:

        @app.get("/metrics", include_in_schema=False)
        async def metrics() -> Response:
            return Response(content=render_metrics(), media_type=metrics_content_type())

    @app.get("/ready", tags=["ops"])
    async def ready(request: Request) -> JSONResponse:
        checks: dict[str, bool] = {}
        engine: AsyncEngine = request.app.state.engine
        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            checks["db"] = True
        except Exception:
            checks["db"] = False

        try:
            checks["redis"] = bool(
                await asyncio.wait_for(
                    request.app.state.redis.ping(),
                    timeout=settings.redis_operation_timeout_seconds,
                )
            )
        except Exception:
            checks["redis"] = False

        try:
            checks["storage"] = bool(await request.app.state.storage.health())
        except Exception:
            checks["storage"] = False

        checks["event_bus"] = request.app.state.event_bus.ready()

        healthy = all(checks.values())
        return JSONResponse(
            status_code=200 if healthy else 503,
            content={"status": "ok" if healthy else "degraded", "checks": checks},
        )

    return app


app = create_app()
