from __future__ import annotations

from typing import Any

from app.orchestration.pipeline import GatewayPipeline


async def test_pipeline_breakers_share_redis_state(env: Any) -> None:
    settings = env.app.state.settings.model_copy(update={"gateway_breaker_backend": "redis"})
    router = env.app.state.gateway_pipeline.router
    first = GatewayPipeline(settings=settings, router=router, redis=env.redis)
    second = GatewayPipeline(settings=settings, router=router, redis=env.redis)

    breaker_a = first.breaker_for("research")
    breaker_b = second.breaker_for("research")
    for _ in range(settings.gateway_breaker_failure_threshold):
        await breaker_a.record_failure()

    allowed, retry_after = await breaker_b.allow()
    assert allowed is False
    assert retry_after > 0

    raw = await env.redis.hgetall("gateway:breaker:v1:research")
    assert raw["state"] == "open"
