"""Integration tests for Redis degradation on request-path write endpoints."""

from __future__ import annotations

import json
from typing import Any

from app.common import metrics
from app.llm.mock import MockLLMClient


class _BrokenRedis:
    async def get(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def set(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def delete(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def getdel(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def smembers(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    def pipeline(self, transaction: bool = True) -> object:
        raise ConnectionError("redis unavailable")


def _degraded(component: str, op: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "stone_redis_degraded_total", {"component": component, "op": op}
        )
        or 0.0
    )


def _auth(tokens: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


def _set_plan(env, payload: dict[str, Any]) -> None:
    env.app.state.sales_action_service.planner.llm_client = MockLLMClient(
        tokens=[json.dumps(payload)]
    )


async def test_idempotent_write_returns_503_when_redis_is_down(env, create_user, login) -> None:
    await create_user("degraded_idem")
    tokens = await login("degraded_idem")
    original = env.app.state.redis
    before = _degraded("idempotency", "acquire")
    env.app.state.redis = _BrokenRedis()
    try:
        response = await env.client.post(
            "/api/v1/agents/sales/cards",
            headers={**_auth(tokens), "Idempotency-Key": "degraded-card-1"},
            json={"name": "degraded-card"},
        )
    finally:
        env.app.state.redis = original

    assert response.status_code == 503, response.text
    assert response.json()["code"] == "idempotency_unavailable"
    assert response.json()["details"] == {"retryable": True}
    assert response.headers["Retry-After"] == "1"
    assert _degraded("idempotency", "acquire") == before + 1


async def test_write_without_idempotency_key_does_not_need_redis(env, create_user, login) -> None:
    await create_user("degraded_no_key")
    tokens = await login("degraded_no_key")
    original = env.app.state.redis
    env.app.state.redis = _BrokenRedis()
    try:
        response = await env.client.post(
            "/api/v1/agents/sales/cards",
            headers=_auth(tokens),
            json={"name": "no-idempotency-card"},
        )
    finally:
        env.app.state.redis = original

    assert response.status_code == 201, response.text


async def test_sales_action_plan_returns_503_when_redis_is_down(env, create_user, login) -> None:
    await create_user("degraded_plan")
    tokens = await login("degraded_plan")
    _set_plan(
        env,
        {
            "action": "create_card",
            "confidence": 0.95,
            "fields": {"name": "张三", "company": "甲公司"},
        },
    )
    original = env.app.state.sales_action_service._pending._redis
    before = _degraded("sales_action", "create")
    env.app.state.sales_action_service._pending._redis = _BrokenRedis()
    try:
        response = await env.client.post(
            "/api/v1/agents/sales/actions/plan",
            headers=_auth(tokens),
            json={"input": "给张三创建一张名片"},
        )
    finally:
        env.app.state.sales_action_service._pending._redis = original

    assert response.status_code == 503, response.text
    assert response.json()["code"] == "action_store_unavailable"
    assert _degraded("sales_action", "create") == before + 1


async def test_research_create_returns_503_when_slots_are_unavailable(
    env, create_user, login
) -> None:
    await create_user("degraded_slot")
    tokens = await login("degraded_slot")
    original = env.app.state.generation_runner.redis
    before = _degraded("slots", "acquire")
    env.app.state.generation_runner.redis = _BrokenRedis()
    try:
        response = await env.client.post(
            "/api/v1/agents/research",
            headers=_auth(tokens),
            json={"topic": "redis degradation", "useSearch": False},
        )
    finally:
        env.app.state.generation_runner.redis = original

    assert response.status_code == 503, response.text
    assert response.json()["code"] == "slot_unavailable"
    assert _degraded("slots", "acquire") == before + 1
