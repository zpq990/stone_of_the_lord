"""Integration tests for auth metrics and the API-key introspection cache."""

from __future__ import annotations

import json
from datetime import timedelta

from app.auth.apikeys import hash_api_key
from app.common import metrics


def _attempts(method: str, result: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "stone_auth_attempts_total", {"method": method, "result": result}
        )
        or 0.0
    )


def _cache(result: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value("stone_auth_api_key_cache_total", {"result": result})
        or 0.0
    )


def _duration_count(method: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value("stone_auth_duration_seconds_count", {"method": method})
        or 0.0
    )


async def test_missing_credentials(env) -> None:
    before = _attempts("none", "missing")
    response = await env.client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert _attempts("none", "missing") == before + 1


async def test_jwt_ok(env, create_user, login) -> None:
    await create_user("metrics_jwt")
    tokens = await login("metrics_jwt")
    before_ok = _attempts("jwt", "ok")
    before_duration = _duration_count("jwt")
    response = await env.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['accessToken']}"}
    )
    assert response.status_code == 200
    assert _attempts("jwt", "ok") == before_ok + 1
    assert _duration_count("jwt") == before_duration + 1


async def test_invalid_jwt(env) -> None:
    before = _attempts("jwt", "invalid_token")
    response = await env.client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}
    )
    assert response.status_code == 401
    assert response.json()["code"] == "invalid_token"
    assert _attempts("jwt", "invalid_token") == before + 1


async def test_api_key_miss_then_hit(env, create_user, login) -> None:
    await create_user("metrics_key")
    tokens = await login("metrics_key")
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    created = await env.client.post(
        "/api/v1/apikeys", headers=headers, json={"name": "metrics", "scopes": ["sales:rw"]}
    )
    assert created.status_code == 201, created.text
    plaintext = created.json()["plaintext"]

    before_miss = _cache("miss")
    before_hit = _cache("hit")
    before_ok = _attempts("api_key", "ok")
    for _ in range(2):
        response = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
        assert response.status_code == 200, response.text
    assert _cache("miss") == before_miss + 1
    assert _cache("hit") == before_hit + 1
    assert _attempts("api_key", "ok") == before_ok + 2


async def test_revoked_key(env, create_user, login) -> None:
    await create_user("metrics_revoke")
    tokens = await login("metrics_revoke")
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    created = await env.client.post(
        "/api/v1/apikeys", headers=headers, json={"name": "metrics", "scopes": ["sales:rw"]}
    )
    body = created.json()
    plaintext = body["plaintext"]

    used = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
    assert used.status_code == 200
    revoked = await env.client.post(f"/api/v1/apikeys/{body['id']}/revoke", headers=headers)
    assert revoked.status_code == 204

    before_revoked = _attempts("api_key", "api_key_revoked")
    before_miss = _cache("miss")
    response = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
    assert response.status_code == 401
    assert response.json()["code"] == "api_key_revoked"
    assert _attempts("api_key", "api_key_revoked") == before_revoked + 1
    assert _cache("miss") == before_miss + 1


async def test_expired_cache_entry(env, create_user, login) -> None:
    await create_user("metrics_expired")
    tokens = await login("metrics_expired")
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    created = await env.client.post(
        "/api/v1/apikeys", headers=headers, json={"name": "metrics", "scopes": ["sales:rw"]}
    )
    plaintext = created.json()["plaintext"]
    cache_key = f"apikey:{hash_api_key(plaintext)}"
    expired_at = env.app.state.clock.now() - timedelta(seconds=5)
    await env.redis.set(cache_key, json.dumps({"expires_at": expired_at.isoformat()}), ex=60)

    before = _cache("expired")
    response = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
    assert response.status_code == 401
    assert response.json()["code"] == "api_key_expired"
    assert _cache("expired") == before + 1
    assert await env.redis.exists(cache_key) == 0


async def test_corrupt_cache_payload(env, create_user, login) -> None:
    await create_user("metrics_corrupt")
    tokens = await login("metrics_corrupt")
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    created = await env.client.post(
        "/api/v1/apikeys", headers=headers, json={"name": "metrics", "scopes": ["sales:rw"]}
    )
    plaintext = created.json()["plaintext"]
    await env.redis.set(f"apikey:{hash_api_key(plaintext)}", "not-json", ex=60)

    before_corrupt = _cache("corrupt")
    before_miss = _cache("miss")
    response = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
    assert response.status_code == 200, response.text
    assert _cache("corrupt") == before_corrupt + 1
    assert _cache("miss") == before_miss


async def test_non_object_cache_payload(env, create_user, login) -> None:
    await create_user("metrics_null")
    tokens = await login("metrics_null")
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    created = await env.client.post(
        "/api/v1/apikeys", headers=headers, json={"name": "metrics", "scopes": ["sales:rw"]}
    )
    plaintext = created.json()["plaintext"]
    # json.loads("null") is valid JSON but not an object; field access raises TypeError.
    await env.redis.set(f"apikey:{hash_api_key(plaintext)}", "null", ex=60)

    before = _cache("corrupt")
    response = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": plaintext})
    assert response.status_code == 200, response.text
    assert _cache("corrupt") == before + 1


async def test_internal_introspect_counts_twice(env, create_user, login) -> None:
    await create_user("metrics_internal")
    tokens = await login("metrics_internal")
    service_token, _ = await env.app.state.auth_service.issue_service_token("tests")

    before = _attempts("jwt", "ok")
    response = await env.client.post(
        "/internal/auth/introspect",
        headers={"Authorization": f"Bearer {service_token}"},
        json={"token": tokens["accessToken"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["active"] is True
    # One sample for the caller's service token, one for the introspected token.
    assert _attempts("jwt", "ok") == before + 2
