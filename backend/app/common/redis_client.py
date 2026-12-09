"""Redis client construction: direct URL or Sentinel-discovered master."""

from __future__ import annotations

from dataclasses import dataclass

from redis.asyncio import Redis
from redis.asyncio.sentinel import Sentinel

from app.core.config import Settings


@dataclass(frozen=True)
class RedisClients:
    """Live Redis client plus the Sentinel manager that owns its discovery."""

    client: Redis
    sentinel: Sentinel | None = None

    async def aclose(self) -> None:
        if self.sentinel is not None:
            await self.sentinel.aclose()
        await self.client.aclose()


def build_redis(settings: Settings) -> RedisClients:
    """Return a client that is transparently re-bound to the Sentinel master.

    With ``STONE_REDIS_SENTINEL_URLS`` unset the previous single-node behavior is
    preserved. Sentinel mode keeps the same ``Redis`` interface, so WATCH/MULTI,
    Lua scripts and Streams behave exactly as before on the current master.
    """
    if not settings.redis_sentinel_list:
        client = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=settings.redis_operation_timeout_seconds,
        )
        return RedisClients(client=client)

    sentinel_kwargs: dict[str, object] = {
        "socket_connect_timeout": settings.redis_operation_timeout_seconds,
        "socket_timeout": settings.redis_operation_timeout_seconds,
    }
    if settings.redis_sentinel_password:
        sentinel_kwargs["password"] = settings.redis_sentinel_password
    sentinel = Sentinel(list(settings.redis_sentinel_list), sentinel_kwargs=sentinel_kwargs)
    client = sentinel.master_for(
        settings.redis_sentinel_master,
        decode_responses=True,
        db=settings.redis_sentinel_db,
        socket_connect_timeout=settings.redis_operation_timeout_seconds,
    )
    return RedisClients(client=client, sentinel=sentinel)
