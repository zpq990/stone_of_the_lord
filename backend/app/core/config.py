"""Application settings (pydantic-settings, STONE_ prefix)."""

from __future__ import annotations

import os
import socket
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


def _default_instance_id() -> str:
    host = socket.gethostname().split(".")[0][:48]
    return f"{host}:{os.getpid()}:{uuid4().hex[:8]}"


def _find_env_file() -> Path | None:
    candidates = [Path.cwd() / ".env", ROOT_DIR / ".env"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="STONE_",
        env_file=_find_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    env: Literal["dev", "test", "prod"] = "dev"
    api_port: int = 9560
    app_name: str = "stone-agent"
    app_version: str = "0.1.0"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://postgres@127.0.0.1:5432/stone_agent_dev"
    redis_url: str = "redis://127.0.0.1:6379/0"
    # Redis HA: when sentinel URLs are set, the app discovers the current master
    # through Sentinel. The client stays a plain redis.asyncio.Redis, so no
    # caller changes and no key-slot constraints (Redis Cluster is not supported).
    redis_sentinel_urls: str | None = None
    redis_sentinel_master: str = "mymaster"
    redis_sentinel_password: str | None = None
    redis_sentinel_db: int = Field(default=0, ge=0)

    storage_backend: Literal["minio", "local"] = "minio"
    minio_endpoint: str = "127.0.0.1:9561"
    minio_access_key: str = "stone"
    minio_secret_key: str = "stone-secret"
    minio_bucket: str = "stone"
    minio_secure: bool = False
    local_storage_dir: Path = ROOT_DIR / "backend" / ".data" / "objects"

    jwt_private_key_path: Path = ROOT_DIR / "backend" / ".secrets" / "jwt_private.pem"
    jwt_public_key_path: Path = ROOT_DIR / "backend" / ".secrets" / "jwt_public.pem"
    jwt_issuer: str = "stone-agent"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 604800
    # Concurrent refresh requests can legitimately reuse a just-rotated token;
    # within this window we return 409 instead of revoking the family.
    refresh_reuse_grace_seconds: int = Field(default=10, ge=0)
    service_token_ttl_seconds: int = 300
    # Compatibility window: service-token introspection also reports admin:*.
    # New consumers should use service:internal and token_type=service; set
    # this to false (and remove the flag next release) once consumers migrate.
    service_token_legacy_admin_scope: bool = True
    api_key_ttl_days: int = 7

    cors_origins: str = "http://127.0.0.1:3000"
    cookie_secure: bool = False
    upload_max_bytes: int = 20 * 1024 * 1024
    upload_max_bytes_image: int = 20 * 1024 * 1024
    upload_max_bytes_audio: int = 100 * 1024 * 1024
    upload_max_bytes_video: int = 200 * 1024 * 1024
    upload_user_quota_bytes: int = 2 * 1024 * 1024 * 1024

    routing_rules_path: Path = ROOT_DIR / "config" / "gateway" / "routing_rules.yaml"
    rate_limit_auth_per_min: int = 60
    rate_limit_anon_per_min: int = 30
    rate_limit_login_per_min: int = 5
    rate_limit_refresh_per_min: int = 30
    # 单次限流 Redis 操作上限；超时后 auth 限流 fail-open，login/sales_action 返回 503
    rate_limit_redis_timeout_seconds: float = Field(default=0.5, gt=0)
    # API Key 缓存读写上限；超时按缓存不可用回退数据库，不阻塞鉴权
    auth_api_key_cache_timeout_seconds: float = Field(default=0.5, gt=0)
    # 其余请求/后台路径的 Redis 操作上限（幂等/刷新令牌/取消/槽位/待确认动作/任务流）
    redis_operation_timeout_seconds: float = Field(default=0.5, gt=0)

    # Gateway LLM fallback (rules miss only)
    gateway_llm_fallback_enabled: bool = True
    gateway_llm_confidence_threshold: float = Field(default=0.6, ge=0.0, le=1.0)
    gateway_llm_timeout_seconds: float = Field(default=8.0, gt=0)
    gateway_llm_max_tokens: int = Field(default=1024, ge=1)
    gateway_llm_model: str | None = None

    # Gateway pipeline circuit breaker (per intent, shared via Redis by default)
    gateway_breaker_enabled: bool = True
    gateway_breaker_backend: Literal["memory", "redis"] = "redis"
    gateway_breaker_failure_threshold: int = Field(default=5, ge=1)
    gateway_breaker_cooldown_seconds: float = Field(default=30.0, gt=0)
    gateway_breaker_half_open_probes: int = Field(default=1, ge=1)
    gateway_breaker_probe_lease_seconds: float = Field(default=180.0, gt=0)
    gateway_breaker_state_ttl_seconds: int = Field(default=3600, ge=60)
    gateway_breaker_redis_timeout_seconds: float = Field(default=0.5, gt=0)

    # Natural-language sales actions
    sales_action_max_tokens: int = Field(default=800, ge=1)
    sales_action_timeout_seconds: float = Field(default=30.0, gt=0)
    sales_action_confidence_threshold: float = Field(default=0.6, ge=0.0, le=1.0)
    sales_action_pending_ttl_seconds: int = Field(default=600, ge=30)
    sales_action_rate_limit_per_min: int = Field(default=20, ge=1)

    default_tenant_id: UUID = UUID(int=0)
    trace_header: str = "X-Trace-Id"

    # Prometheus metrics (unauthenticated like /health; expose on the internal network only)
    metrics_enabled: bool = True

    # LLM
    llm_provider: Literal["opencode", "litellm", "mock"] = "opencode"
    opencode_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENCODE_API_KEY", "STONE_OPENCODE_API_KEY"),
    )
    opencode_base_url: str = "https://opencode.ai/zen/go"
    litellm_base_url: str = "http://127.0.0.1:9564/v1"
    litellm_api_key: str | None = None
    llm_default_model: str = "llm/deepseek-v4-pro"
    llm_timeout_seconds: float = 120.0
    llm_max_tokens: int = 4096
    llm_temperature: float = 0.7
    llm_mock_delay_seconds: float = Field(default=0.0, ge=0)
    llm_providers_path: Path = ROOT_DIR / "config" / "registry" / "llm_providers.yaml"

    # Search
    search_provider: Literal["searxng", "mock", "none"] = "searxng"
    searxng_base_url: str = "http://127.0.0.1:9563"
    search_engines: str = "google,bing,duckduckgo"
    search_timeout_seconds: float = 10.0
    search_limit: int = 5
    search_cache_enabled: bool = True
    search_cache_ttl_seconds: int = Field(default=3600, gt=0)
    search_cache_empty_ttl_seconds: int = Field(default=300, gt=0)
    search_cache_error_ttl_seconds: int = Field(default=60, gt=0)
    search_sources_path: Path = ROOT_DIR / "config" / "registry" / "search_sources.yaml"

    # Deep research (LangGraph query planning + reflection)
    research_deep_enabled: bool = True
    research_deep_max_queries: int = Field(default=4, ge=1, le=8)
    research_deep_max_rounds: int = Field(default=2, ge=1, le=3)
    research_deep_max_results: int = Field(default=20, ge=1, le=50)
    research_deep_llm_max_tokens: int = Field(default=1024, ge=64, le=2048)
    research_deep_timeout_seconds: float = Field(default=90.0, gt=0)

    # Generation / SSE
    generation_max_concurrent: int = 2
    sse_ping_seconds: float = 15.0

    # Task SSE event log (Redis Stream; bounded replay across workers)
    task_stream_ttl_seconds: int = Field(default=3600, gt=0)
    task_stream_max_events: int = Field(default=20000, gt=0)
    task_stream_read_block_ms: int = Field(default=1000, ge=50, le=30000)
    task_stream_status_check_seconds: float = Field(default=5.0, gt=0)

    # Cooperative cancellation signals (Redis; read by the owning worker)
    cancellation_poll_seconds: float = Field(default=0.5, gt=0, le=5)
    cancellation_ttl_seconds: int = Field(default=3600, gt=0)
    cancellation_wait_seconds: float = Field(default=2.0, ge=0, le=30)

    # Domain event bus (in-process default; NATS JetStream for multi-worker)
    event_bus_backend: Literal["inprocess", "nats"] = "inprocess"
    nats_url: str = "nats://127.0.0.1:9565"
    nats_event_stream: str = "STONE_EVENTS"
    nats_event_subject_prefix: str = "events"
    nats_event_retention_seconds: int = Field(default=86400, ge=60)
    nats_event_max_msgs: int = Field(default=1_000_000, ge=1)
    nats_connect_timeout_seconds: float = Field(default=2.0, gt=0)
    nats_publish_timeout_seconds: float = Field(default=2.0, gt=0)
    nats_consumer_ack_wait_seconds: int = Field(default=30, ge=1)
    nats_consumer_max_deliver: int = Field(default=5, ge=1)
    nats_consumer_max_ack_pending: int = Field(default=100, ge=1)

    # Task ownership leases (multi-worker safety foundation)
    instance_id: str = Field(default_factory=_default_instance_id)
    task_lease_ttl_seconds: int = Field(default=90, gt=0)
    task_lease_heartbeat_seconds: int = Field(default=20, gt=0)
    task_reconcile_interval_seconds: int = Field(default=30, gt=0)
    task_maintenance_enabled: bool = True
    generation_reconcile_on_startup: bool = True

    # Redis concurrency-slot leases (crash-safe per-user slots)
    slot_lease_ttl_seconds: int = Field(default=90, gt=0)
    slot_lease_heartbeat_seconds: int = Field(default=20, gt=0)
    slot_lease_maintenance_enabled: bool = True

    # Graceful shutdown budget for the lifespan finally block
    shutdown_timeout_seconds: float = Field(default=10.0, ge=0)

    # Instance identity guard (detects two live processes sharing instance_id)
    instance_guard_enabled: bool = True
    instance_guard_ttl_seconds: int = Field(default=60, gt=0)
    instance_guard_interval_seconds: int = Field(default=20, gt=0)

    # Video agent (async ffmpeg rendering)
    video_enabled: bool = True
    video_reconcile_on_startup: bool = True
    video_renderer: Literal["ffmpeg", "mock"] = "ffmpeg"
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    video_max_images: int = 10
    video_max_concurrent: int = 1
    video_default_image_seconds: float = 3.0
    video_render_timeout_seconds: float = 600.0
    video_max_edge: int = 1920
    video_fps: int = 30
    video_crf: int = 23
    video_preset: str = "veryfast"
    video_output_max_bytes: int = 500 * 1024 * 1024
    video_script_max_tokens: int = 1200
    video_storyboard_max_shots: int = Field(default=8, ge=1, le=20)
    video_storyboard_max_tokens: int = Field(default=800, gt=0)
    # v1.20 material auto-selection: pick library images when fewer than target are supplied.
    video_auto_material_enabled: bool = True
    video_auto_material_target: int = Field(default=5, ge=1, le=10)
    video_auto_material_candidates: int = Field(default=50, ge=1, le=100)
    video_material_max_tokens: int = Field(default=1024, gt=0)
    video_material_timeout_seconds: float = Field(default=20.0, gt=0)
    video_subtitle_font: str = "Microsoft YaHei"
    # v1.21 Pillow data cards (orchestration imageSource=generate)
    video_card_width: int = Field(default=1080, ge=64, le=4096)
    video_card_height: int = Field(default=1920, ge=64, le=4096)
    video_card_font_path: Path | None = None
    video_tts_provider: Literal["edge", "mock", "none"] = "edge"
    video_tts_voice: str = "zh-CN-XiaoxiaoNeural"
    video_tts_rate: str = "+0%"
    video_tts_timeout_seconds: float = Field(default=60.0, gt=0)
    video_temp_dir: Path = ROOT_DIR / "backend" / ".data" / "video"

    # Orchestration (sales data -> video, single worker)
    orchestration_reconcile_on_startup: bool = True
    orchestration_poll_seconds: float = Field(default=1.0, gt=0)
    orchestration_context_max_chars: int = Field(default=6000, ge=500)

    # Embeddings / retrieval
    embedding_provider: Literal["fastembed", "hash", "none"] = "fastembed"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_dimension: int = Field(default=512, ge=1)
    embedding_cache_dir: Path = ROOT_DIR / "backend" / ".data" / "fastembed"
    retrieval_enabled: bool = True
    retrieval_top_k: int = Field(default=3, ge=1, le=20)
    retrieval_min_score: float = Field(default=0.2, ge=-1.0, le=1.0)
    retrieval_timeout_seconds: float = Field(default=10.0, gt=0)

    test_database_url: str | None = None
    test_redis_url: str | None = None

    @property
    def search_engine_list(self) -> tuple[str, ...]:
        return tuple(engine.strip() for engine in self.search_engines.split(",") if engine.strip())

    @property
    def redis_sentinel_list(self) -> tuple[tuple[str, int], ...]:
        if not self.redis_sentinel_urls:
            return ()
        result: list[tuple[str, int]] = []
        for raw in self.redis_sentinel_urls.split(","):
            entry = raw.strip()
            if not entry:
                continue
            host, _, port = entry.rpartition(":")
            result.append((host, int(port)))
        return tuple(result)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def upload_limit_for(self, material_type: str) -> int:
        limits = {
            "image": self.upload_max_bytes_image,
            "audio": self.upload_max_bytes_audio,
            "video": self.upload_max_bytes_video,
        }
        return limits.get(material_type, self.upload_max_bytes)

    @model_validator(mode="after")
    def _resolve_paths(self) -> Settings:
        for name in (
            "local_storage_dir",
            "jwt_private_key_path",
            "jwt_public_key_path",
            "routing_rules_path",
            "llm_providers_path",
            "search_sources_path",
            "embedding_cache_dir",
            "video_temp_dir",
            "video_card_font_path",
        ):
            value = getattr(self, name)
            if value is not None and not value.is_absolute():
                setattr(self, name, ROOT_DIR / value)
        return self

    @model_validator(mode="after")
    def _normalize_instance_and_lease(self) -> Settings:
        if not self.instance_id.strip():
            self.instance_id = _default_instance_id()
        if self.task_lease_heartbeat_seconds >= self.task_lease_ttl_seconds:
            raise ValueError(
                "STONE_TASK_LEASE_HEARTBEAT_SECONDS must be smaller than "
                "STONE_TASK_LEASE_TTL_SECONDS"
            )
        if self.slot_lease_heartbeat_seconds >= self.slot_lease_ttl_seconds:
            raise ValueError(
                "STONE_SLOT_LEASE_HEARTBEAT_SECONDS must be smaller than "
                "STONE_SLOT_LEASE_TTL_SECONDS"
            )
        if self.instance_guard_interval_seconds >= self.instance_guard_ttl_seconds:
            raise ValueError(
                "STONE_INSTANCE_GUARD_INTERVAL_SECONDS must be smaller than "
                "STONE_INSTANCE_GUARD_TTL_SECONDS"
            )
        if self.redis_sentinel_urls:
            for raw in self.redis_sentinel_urls.split(","):
                entry = raw.strip()
                if not entry:
                    continue
                host, sep, port = entry.rpartition(":")
                if not sep or not host or not port.isdigit() or not (1 <= int(port) <= 65535):
                    raise ValueError(f"Invalid Redis Sentinel address: {entry}")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
