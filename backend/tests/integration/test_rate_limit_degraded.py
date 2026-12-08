"""Integration tests for rate-limit degradation and service-token isolation."""

from __future__ import annotations

import json
from datetime import timedelta

from app.auth.apikeys import hash_api_key
from app.common import metrics


def _fail_open(scope: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "stone_rate_limit_fail_open_total", {"scope": scope, "op": "check"}
        )
        or 0.0
    )


def _cache(result: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value("stone_auth_api_key_cache_total", {"result": result})
        or 0.0
    )


class _BrokenRedis:
    """Redis double whose pipeline and API-key cache calls all fail."""

    def pipeline(self, transaction: bool = True) -> object:
        raise ConnectionError("redis unavailable")

    async def get(self, key: str) -> None:
        raise ConnectionError("redis unavailable")

    async def set(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def delete(self, *args: object) -> None:
        raise ConnectionError("redis unavailable")


class _WriteBrokenRedis:
    """Cache miss, but every write fails."""

    async def get(self, key: str) -> None:
        return None

    async def set(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def delete(self, *args: object) -> None:
        raise ConnectionError("redis unavailable")


class _DeleteBrokenRedis:
    def __init__(self, inner: object) -> None:
        self.inner = inner

    async def get(self, key: str) -> object:
        return await self.inner.get(key)  # type: ignore[attr-defined]

    async def set(self, *args: object, **kwargs: object) -> object:
        return await self.inner.set(*args, **kwargs)  # type: ignore[attr-defined]

    async def delete(self, *args: object) -> None:
        raise ConnectionError("redis unavailable")


async def test_jwt_me_fails_open_when_limiter_unavailable(env, create_user, login) -> None:
    await create_user("degraded_jwt")
    tokens = await login("degraded_jwt")
    original = env.app.state.redis
    before = _fail_open("auth")
    env.app.state.redis = _BrokenRedis()
    try:
        response = await env.client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['accessToken']}"}
        )
    finally:
        env.app.state.redis = original
    assert response.status_code == 200, response.text
    assert response.json()["username"] == "degraded_jwt"
    assert _fail_open("auth") == before + 1


async def test_login_returns_503_when_limiter_unavailable(env, create_user) -> None:
    await create_user("degraded_login")
    original = env.app.state.redis
    env.app.state.redis = _BrokenRedis()
    try:
        response = await env.client.post(
            "/api/v1/auth/login",
            json={"username": "degraded_login", "password": "password123"},
        )
    finally:
        env.app.state.redis = original
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "rate_limit_unavailable"
    assert response.json()["details"] == {"retryable": True}
    assert response.headers["retry-after"] == "1"


async def test_service_token_is_rejected_before_rate_limiting(env) -> None:
    token, _ = await env.app.state.auth_service.issue_service_token("degraded-service")
    headers = {"Authorization": f"Bearer {token}"}

    me = await env.client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 403, me.text
    assert me.json()["code"] == "insufficient_scope"
    assert me.json()["details"]["reason"] == "service_principal"

    route = await env.client.post("/api/v1/gateway/route", headers=headers, json={"input": "hi"})
    assert route.status_code == 403, route.text
    assert route.json()["details"]["reason"] == "service_principal"

    # The central rejection happens before the limiter, even when Redis is down.
    original = env.app.state.redis
    before = _fail_open("auth")
    env.app.state.redis = _BrokenRedis()
    try:
        rejected = await env.client.get("/api/v1/auth/me", headers=headers)
    finally:
        env.app.state.redis = original
    assert rejected.status_code == 403, rejected.text
    assert _fail_open("auth") == before


async def test_sales_action_fails_closed_when_limiter_unavailable(env, create_user, login) -> None:
    await create_user("degraded_sales")
    tokens = await login("degraded_sales")
    original = env.app.state.redis
    env.app.state.redis = _BrokenRedis()
    try:
        response = await env.client.post(
            "/api/v1/agents/sales/actions/plan",
            headers={"Authorization": f"Bearer {tokens['accessToken']}"},
            json={"input": "创建张三"},
        )
    finally:
        env.app.state.redis = original
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "rate_limit_unavailable"


async def test_api_key_cache_read_error_falls_back_to_db(env, create_user, login) -> None:
    await create_user("cache_error")
    tokens = await login("cache_error")
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    created = await env.client.post(
        "/api/v1/apikeys", headers=headers, json={"name": "cache", "scopes": ["sales:rw"]}
    )
    plaintext = created.json()["plaintext"]

    original = env.app.state.auth_service.redis
    before_error = _cache("error")
    before_miss = _cache("miss")
    env.app.state.auth_service.redis = _BrokenRedis()
    try:
        response = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
    finally:
        env.app.state.auth_service.redis = original
    assert response.status_code == 200, response.text
    assert response.json()["username"] == "cache_error"
    assert _cache("error") == before_error + 1
    assert _cache("miss") == before_miss


async def test_api_key_cache_write_error_does_not_fail_request(env, create_user, login) -> None:
    await create_user("cache_write")
    tokens = await login("cache_write")
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    created = await env.client.post(
        "/api/v1/apikeys", headers=headers, json={"name": "cache", "scopes": ["sales:rw"]}
    )
    plaintext = created.json()["plaintext"]

    original = env.app.state.auth_service.redis
    before_error = _cache("error")
    before_miss = _cache("miss")
    env.app.state.auth_service.redis = _WriteBrokenRedis()
    try:
        response = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
    finally:
        env.app.state.auth_service.redis = original
    assert response.status_code == 200, response.text
    assert _cache("miss") == before_miss + 1
    assert _cache("error") == before_error


async def test_corrupt_cache_delete_failure_falls_back_to_db(env, create_user, login) -> None:
    await create_user("cache_corrupt_delete")
    tokens = await login("cache_corrupt_delete")
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    created = await env.client.post(
        "/api/v1/apikeys", headers=headers, json={"name": "cache", "scopes": ["sales:rw"]}
    )
    plaintext = created.json()["plaintext"]
    await env.redis.set(f"apikey:{hash_api_key(plaintext)}", "not-json", ex=60)

    original = env.app.state.auth_service.redis
    before = _cache("corrupt")
    env.app.state.auth_service.redis = _DeleteBrokenRedis(original)
    try:
        response = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
    finally:
        env.app.state.auth_service.redis = original
    assert response.status_code == 200, response.text
    assert _cache("corrupt") == before + 1


async def test_expired_cache_delete_failure_still_returns_expired(env, create_user, login) -> None:
    await create_user("cache_expired_delete")
    tokens = await login("cache_expired_delete")
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    created = await env.client.post(
        "/api/v1/apikeys", headers=headers, json={"name": "cache", "scopes": ["sales:rw"]}
    )
    plaintext = created.json()["plaintext"]
    expired_at = env.app.state.clock.now() - timedelta(seconds=1)
    await env.redis.set(
        f"apikey:{hash_api_key(plaintext)}",
        json.dumps({"expires_at": expired_at.isoformat()}),
        ex=60,
    )

    original = env.app.state.auth_service.redis
    before = _cache("expired")
    env.app.state.auth_service.redis = _DeleteBrokenRedis(original)
    try:
        response = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
    finally:
        env.app.state.auth_service.redis = original
    assert response.status_code == 401, response.text
    assert response.json()["code"] == "api_key_expired"
    assert _cache("expired") == before + 1
