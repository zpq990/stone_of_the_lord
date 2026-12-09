"""Unit tests for the Redis client builder (direct URL vs Sentinel)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from redis.asyncio.connection import ConnectionPool
from redis.asyncio.sentinel import SentinelConnectionPool

from app.common.redis_client import build_redis
from app.core.config import Settings


def _settings(**overrides: object) -> Settings:
    base = Settings()
    return base.model_copy(update=overrides)


async def test_direct_mode_keeps_plain_redis_client() -> None:
    settings = _settings(redis_sentinel_urls=None, redis_url="redis://127.0.0.1:6379/0")

    clients = build_redis(settings)
    try:
        assert clients.sentinel is None
        assert isinstance(clients.client.connection_pool, ConnectionPool)
        assert not isinstance(clients.client.connection_pool, SentinelConnectionPool)
        assert clients.client.connection_pool.connection_kwargs["decode_responses"] is True
    finally:
        await clients.aclose()


async def test_sentinel_mode_discovers_master() -> None:
    settings = _settings(
        redis_sentinel_urls="127.0.0.1:26379, 127.0.0.1:26380",
        redis_sentinel_master="stone-master",
        redis_sentinel_password="s3cret",
        redis_sentinel_db=2,
        redis_operation_timeout_seconds=0.25,
    )

    clients = build_redis(settings)
    try:
        assert clients.sentinel is not None
        assert len(clients.sentinel.sentinels) == 2
        pool = clients.client.connection_pool
        assert isinstance(pool, SentinelConnectionPool)
        assert pool.service_name == "stone-master"
        assert pool.is_master is True
        assert pool.connection_kwargs["decode_responses"] is True
        assert pool.connection_kwargs["db"] == 2
        assert pool.connection_kwargs["socket_connect_timeout"] == 0.25
    finally:
        await clients.aclose()


def test_sentinel_addresses_are_validated() -> None:
    with pytest.raises(ValidationError):
        Settings(redis_sentinel_urls="127.0.0.1")
    with pytest.raises(ValidationError):
        Settings(redis_sentinel_urls="127.0.0.1:not-a-port")
    with pytest.raises(ValidationError):
        Settings(redis_sentinel_urls="127.0.0.1:70000")


def test_sentinel_url_property_parses_whitespace_and_empties() -> None:
    settings = _settings(redis_sentinel_urls=" 127.0.0.1:26379 , ,sentinel.local:26380 ")

    assert settings.redis_sentinel_list == (
        ("127.0.0.1", 26379),
        ("sentinel.local", 26380),
    )
    assert _settings(redis_sentinel_urls=None).redis_sentinel_list == ()
    assert _settings(redis_sentinel_urls="   ").redis_sentinel_list == ()
