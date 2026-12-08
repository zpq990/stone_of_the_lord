"""Integration tests for auth token-store degradation."""

from __future__ import annotations

from app.common import metrics


class _BrokenRedis:
    async def get(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def set(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def delete(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def smembers(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    def pipeline(self, transaction: bool = True) -> object:
        raise ConnectionError("redis unavailable")


def _degraded(op: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "stone_redis_degraded_total", {"component": "auth", "op": op}
        )
        or 0.0
    )


async def test_login_token_store_failure_returns_503(env, create_user) -> None:
    await create_user("degraded_login", "password123")
    service = env.app.state.auth_service
    original = service.redis
    before = _degraded("store")
    service.redis = _BrokenRedis()
    try:
        response = await env.client.post(
            "/api/v1/auth/login",
            json={"username": "degraded_login", "password": "password123"},
        )
    finally:
        service.redis = original

    assert response.status_code == 503, response.text
    body = response.json()
    assert body["code"] == "auth_unavailable"
    assert body["details"] == {"retryable": True}
    assert response.headers["Retry-After"] == "1"
    assert _degraded("store") == before + 1


async def test_refresh_get_failure_does_not_consume_token(env, create_user) -> None:
    await create_user("degraded_refresh", "password123")
    login = await env.client.post(
        "/api/v1/auth/login",
        json={"username": "degraded_refresh", "password": "password123"},
    )
    assert login.status_code == 200
    cookie = login.cookies.get("stone_refresh")
    assert cookie

    service = env.app.state.auth_service
    original = service.redis
    before = _degraded("refresh")
    service.redis = _BrokenRedis()
    try:
        degraded = await env.client.post("/api/v1/auth/refresh")
    finally:
        service.redis = original

    assert degraded.status_code == 503, degraded.text
    assert degraded.json()["code"] == "auth_unavailable"
    assert _degraded("refresh") == before + 1

    # The GET failed before any DELETE, so the original token is still usable.
    env.client.cookies.set("stone_refresh", cookie)
    recovered = await env.client.post("/api/v1/auth/refresh")
    assert recovered.status_code == 200, recovered.text


async def test_logout_is_best_effort_when_redis_is_down(env, create_user) -> None:
    await create_user("degraded_logout", "password123")
    login = await env.client.post(
        "/api/v1/auth/login",
        json={"username": "degraded_logout", "password": "password123"},
    )
    assert login.status_code == 200

    service = env.app.state.auth_service
    original = service.redis
    before = _degraded("delete")
    service.redis = _BrokenRedis()
    try:
        response = await env.client.post("/api/v1/auth/logout")
    finally:
        service.redis = original

    assert response.status_code == 204
    assert _degraded("delete") == before + 1


async def test_change_password_survives_revoke_failure(env, create_user, login) -> None:
    await create_user("degraded_password", "password123")
    result = await login("degraded_password", "password123")

    service = env.app.state.auth_service
    original = service.redis
    before = _degraded("revoke")
    service.redis = _BrokenRedis()
    try:
        response = await env.client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {result['accessToken']}"},
            json={
                "oldPassword": "password123",
                "newPassword": "new-password-123",
            },
        )
    finally:
        service.redis = original

    assert response.status_code == 204
    assert _degraded("revoke") == before + 1

    new_login = await login("degraded_password", "new-password-123")
    assert new_login["accessToken"]


class _RotationBrokenRedis:
    def __init__(self, inner: object) -> None:
        self.inner = inner

    async def get(self, *args: object, **kwargs: object) -> object:
        return await self.inner.get(*args, **kwargs)  # type: ignore[attr-defined]

    def pipeline(self, transaction: bool = True) -> object:
        raise ConnectionError("redis unavailable")


async def test_refresh_rotation_failure_keeps_old_token(env, create_user) -> None:
    await create_user("degraded_rotation", "password123")
    login = await env.client.post(
        "/api/v1/auth/login",
        json={"username": "degraded_rotation", "password": "password123"},
    )
    assert login.status_code == 200
    cookie = login.cookies.get("stone_refresh")
    assert cookie

    service = env.app.state.auth_service
    original = service.redis
    service.redis = _RotationBrokenRedis(original)
    try:
        degraded = await env.client.post("/api/v1/auth/refresh")
    finally:
        service.redis = original

    assert degraded.status_code == 503, degraded.text
    assert degraded.json()["code"] == "auth_unavailable"

    # MULTI/EXEC never ran, so deleting the old token and writing the new one
    # both rolled back; the original refresh token remains usable.
    env.client.cookies.set("stone_refresh", cookie)
    recovered = await env.client.post("/api/v1/auth/refresh")
    assert recovered.status_code == 200, recovered.text
