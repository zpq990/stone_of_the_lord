from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import fakeredis.aioredis
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.generation import GenerationRunner
from app.agents.sales.actions.pending import PendingActionStore
from app.agents.sales.actions.planner import SalesActionPlanner
from app.agents.sales.actions.service import SalesActionService
from app.agents.sales.service import SalesAgentService
from app.agents.video.runner import VideoJobRunner
from app.agents.video.service import VideoService
from app.agents.video.tts import MockTTSProvider
from app.auth.crypto import hash_password
from app.auth.models import User
from app.auth.service import AuthService
from app.common.task_stream import TaskStreamStore
from app.core.config import Settings
from app.core.keys import load_keys
from app.data_layer.service import DataLayerService
from app.db.uow import uow_factory_from_session_factory
from app.embeddings.hash import HashEmbeddingProvider
from app.llm.mock import MockLLMClient
from app.main import create_app
from app.orchestration.run_runner import OrchestrationRunner
from app.orchestration.run_service import OrchestrationService
from app.retrieval.service import RetrievalService
from app.tools.search.factory import build_search_tool
from app.tools.search.mock import MockSearchProvider
from tests.fakes.video import FakeVideoRenderer


@pytest.fixture
def settings(tmp_path) -> Settings:
    base = Settings()
    test_db = base.test_database_url or base.database_url
    return base.model_copy(
        update={
            "env": "test",
            "database_url": test_db,
            "storage_backend": "local",
            "local_storage_dir": tmp_path / "objects",
            "gateway_llm_fallback_enabled": False,
            "gateway_breaker_backend": "memory",
            "embedding_provider": "hash",
            "embedding_dimension": 512,
            "retrieval_enabled": True,
            "retrieval_top_k": 3,
            "retrieval_min_score": 0.0,
            "video_reconcile_on_startup": False,
            "video_renderer": "mock",
            "video_tts_provider": "mock",
            "video_temp_dir": tmp_path / "video",
            "orchestration_reconcile_on_startup": False,
            "orchestration_poll_seconds": 0.05,
            "generation_reconcile_on_startup": False,
            "task_maintenance_enabled": False,
            "task_lease_ttl_seconds": 3600,
            "slot_lease_maintenance_enabled": False,
            "slot_lease_ttl_seconds": 3600,
            "instance_guard_enabled": False,
            "task_stream_read_block_ms": 50,
            "task_stream_status_check_seconds": 0.05,
            "cancellation_poll_seconds": 0.02,
            "cancellation_wait_seconds": 2.0,
        }
    )


@pytest.fixture
def app(settings: Settings):
    return create_app(settings)


@dataclass
class TestEnv:
    app: Any
    client: AsyncClient
    session_factory: async_sessionmaker[AsyncSession]
    redis: Any


@pytest.fixture
async def env(app) -> AsyncIterator[TestEnv]:
    async with app.router.lifespan_context(app):
        engine = app.state.engine
        connection = await engine.connect()
        transaction = await connection.begin()
        session_factory = async_sessionmaker(
            bind=connection,
            expire_on_commit=False,
            autoflush=False,
            join_transaction_mode="create_savepoint",
        )
        uow_factory = uow_factory_from_session_factory(session_factory)
        fake_redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
        settings = app.state.settings
        keys = load_keys(settings.jwt_private_key_path, settings.jwt_public_key_path)
        task_stream = TaskStreamStore(
            fake_redis,
            ttl_seconds=settings.task_stream_ttl_seconds,
            max_events=settings.task_stream_max_events,
        )

        app.state.uow_factory = uow_factory
        app.state.redis = fake_redis
        app.state.task_stream = task_stream
        app.state.gateway_pipeline.task_stream = task_stream
        app.state.data_layer = DataLayerService(uow_factory, app.state.event_bus, app.state.clock)
        app.state.auth_service = AuthService(
            settings, fake_redis, uow_factory, app.state.clock, keys
        )
        app.state.llm_client = MockLLMClient()
        app.state.search_provider = MockSearchProvider()
        app.state.search_tool = build_search_tool(
            settings, fake_redis, provider=app.state.search_provider
        )
        app.state.sales_action_service = SalesActionService(
            planner=SalesActionPlanner(
                llm_client=app.state.llm_client,
                registry=app.state.model_registry,
                timeout_seconds=settings.sales_action_timeout_seconds,
                max_tokens=settings.sales_action_max_tokens,
                confidence_threshold=settings.sales_action_confidence_threshold,
            ),
            pending=PendingActionStore(fake_redis, settings.sales_action_pending_ttl_seconds),
            sales=SalesAgentService(app.state.data_layer),
        )
        app.state.generation_runner = GenerationRunner(
            settings=settings,
            redis=fake_redis,
            data_layer=app.state.data_layer,
            registry=app.state.model_registry,
            llm_client=app.state.llm_client,
            clock=app.state.clock,
            task_stream=task_stream,
        )
        fake_renderer = FakeVideoRenderer()
        app.state.video_renderer = fake_renderer
        app.state.video_job_runner = VideoJobRunner(
            settings=settings,
            redis=fake_redis,
            data_layer=app.state.data_layer,
            storage=app.state.storage,
            registry=app.state.model_registry,
            llm_client=app.state.llm_client,
            clock=app.state.clock,
            renderer=fake_renderer,
            tts_provider=MockTTSProvider(),
        )
        video_service = VideoService(
            settings=settings,
            data_layer=app.state.data_layer,
            runner=app.state.video_job_runner,
        )
        app.state.video_service = video_service
        app.state.orchestration_runner = OrchestrationRunner(
            settings=settings,
            data_layer=app.state.data_layer,
            video_service=video_service,
        )
        app.state.orchestration_service = OrchestrationService(
            settings=settings,
            data_layer=app.state.data_layer,
            video_service=video_service,
            runner=app.state.orchestration_runner,
        )
        provider = HashEmbeddingProvider(settings.embedding_dimension)
        # Background indexing on the shared test connection conflicts with the
        # outer transaction; tests index explicitly when needed.
        app.state.vector_index = None
        app.state.retrieval = RetrievalService(session_factory, provider, settings)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            try:
                yield TestEnv(
                    app=app,
                    client=client,
                    session_factory=session_factory,
                    redis=fake_redis,
                )
            finally:
                # The generation runner owns detached producers; waiting here
                # keeps them from writing on this test's single connection
                # after teardown.
                try:
                    await asyncio.wait_for(app.state.generation_runner.wait_idle(), timeout=10)
                except TimeoutError:
                    await app.state.generation_runner.shutdown()
                try:
                    await asyncio.wait_for(app.state.orchestration_runner.wait_idle(), timeout=10)
                except TimeoutError:
                    await app.state.orchestration_runner.shutdown()
                try:
                    await asyncio.wait_for(app.state.video_job_runner.wait_idle(), timeout=10)
                except TimeoutError:
                    await app.state.video_job_runner.shutdown()
                await app.state.event_bus.drain()
                await transaction.rollback()
                await connection.close()
                await fake_redis.aclose()


@pytest.fixture
def client(env: TestEnv) -> AsyncClient:
    return env.client


class SerializedDataLayer:
    """Serialize data-layer calls for the single-connection test harness.

    The `env` fixture binds every session to one connection so each test can
    roll back. Concurrent aggregate producers would otherwise open overlapping
    savepoints on that connection, which SQLAlchemy rejects. Production uses a
    pooled session per call, so this shim is test-only.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self._lock = asyncio.Lock()

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        async def serialized(*args: Any, **kwargs: Any) -> Any:
            async with self._lock:
                return await attr(*args, **kwargs)

        return serialized


@pytest.fixture
def serialized_data_layer(env: TestEnv):
    inner = env.app.state.data_layer
    wrapped = SerializedDataLayer(inner)
    env.app.state.data_layer = wrapped
    env.app.state.generation_runner.data_layer = wrapped
    env.app.state.video_job_runner.data_layer = wrapped
    env.app.state.video_service.data_layer = wrapped
    env.app.state.orchestration_runner.data_layer = wrapped
    env.app.state.orchestration_service.data_layer = wrapped
    # The event indexer and retrieval service also hold the single-connection
    # session factory; disable them so only the serialized data layer touches it.
    vector_index = getattr(env.app.state, "vector_index", None)
    retrieval = getattr(env.app.state, "retrieval", None)
    env.app.state.vector_index = None
    env.app.state.retrieval = None
    yield wrapped
    env.app.state.data_layer = inner
    env.app.state.generation_runner.data_layer = inner
    env.app.state.video_job_runner.data_layer = inner
    env.app.state.video_service.data_layer = inner
    env.app.state.orchestration_runner.data_layer = inner
    env.app.state.orchestration_service.data_layer = inner
    env.app.state.vector_index = vector_index
    env.app.state.retrieval = retrieval


@pytest.fixture
def create_user(env: TestEnv):
    async def _create(
        username: str,
        password: str = "password123",
        role: str = "user",
    ) -> User:
        async with env.session_factory() as session:
            user = User(
                tenant_id=env.app.state.settings.default_tenant_id,
                username=username,
                password_hash=hash_password(password),
                role=role,
                status="active",
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
            return user

    return _create


@pytest.fixture
def login(env: TestEnv):
    async def _login(username: str, password: str = "password123") -> dict:
        response = await env.client.post(
            "/api/v1/auth/login",
            json={"username": username, "password": password},
        )
        assert response.status_code == 200, response.text
        return response.json()

    return _login
