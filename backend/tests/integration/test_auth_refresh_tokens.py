"""Integration tests for persistent refresh tokens and token families."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select

from app.auth.maintenance import purge_expired_refresh_tokens
from app.auth.models import RefreshToken, User
from app.auth.tokens import refresh_jti
from app.common import metrics
from tests.conftest import TestEnv as Env


class _BrokenRedis:
    def pipeline(self, transaction: bool = True) -> object:
        raise ConnectionError("redis unavailable")

    async def get(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def set(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")


async def _login(env: Env, username: str, password: str = "password123") -> str:
    response = await env.client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    cookie = response.cookies.get("stone_refresh")
    assert cookie
    return cookie


async def _refresh(env: Env, cookie: str):
    env.client.cookies.set("stone_refresh", cookie)
    return await env.client.post("/api/v1/auth/refresh")


async def _rows(env: Env, user_id) -> list[RefreshToken]:
    async with env.session_factory() as session:
        result = await session.execute(select(RefreshToken).where(RefreshToken.user_id == user_id))
        return list(result.scalars().all())


async def _set_user_status(env: Env, user_id, status: str) -> None:
    async with env.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.status = status
        await session.commit()


async def test_refresh_rotates_within_one_family(env, create_user) -> None:
    user = await create_user("rt_rotate", "password123")
    first = await _login(env, "rt_rotate")

    rows = await _rows(env, user.id)
    assert len(rows) == 1
    assert rows[0].jti == refresh_jti(first)
    assert rows[0].rotated_at is None
    assert rows[0].family_id

    response = await _refresh(env, first)
    assert response.status_code == 200, response.text
    second = response.cookies.get("stone_refresh")
    assert second and second != first

    rows = await _rows(env, user.id)
    assert len(rows) == 2
    old = next(row for row in rows if row.jti == refresh_jti(first))
    new = next(row for row in rows if row.jti == refresh_jti(second))
    assert old.rotated_at is not None
    assert old.replaced_by == refresh_jti(second)
    assert new.rotated_at is None
    assert new.family_id == old.family_id


async def test_refresh_reuse_outside_grace_revokes_family(env, create_user, monkeypatch) -> None:
    user = await create_user("rt_reuse", "password123")
    monkeypatch.setattr(env.app.state.settings, "refresh_reuse_grace_seconds", 0)
    first = await _login(env, "rt_reuse")
    rotated = await _refresh(env, first)
    assert rotated.status_code == 200, rotated.text
    second = rotated.cookies.get("stone_refresh")
    assert second

    before = metrics.REGISTRY.get_sample_value("stone_refresh_token_reuse_total") or 0.0
    replayed = await _refresh(env, first)
    assert replayed.status_code == 401, replayed.text
    assert replayed.json()["code"] == "refresh_token_reused"
    assert (
        metrics.REGISTRY.get_sample_value("stone_refresh_token_reuse_total") or 0.0
    ) == before + 1

    # Reuse revokes the whole family, including the token issued by the winner.
    revoked = await _refresh(env, second)
    assert revoked.status_code == 401
    assert revoked.json()["code"] == "invalid_token"

    rows = await _rows(env, user.id)
    assert rows
    assert all(row.revoked_at is not None for row in rows)
    assert {row.revoked_reason for row in rows} == {"reuse"}


async def test_refresh_reuse_within_grace_is_retryable(env, create_user, monkeypatch) -> None:
    await create_user("rt_grace", "password123")
    monkeypatch.setattr(env.app.state.settings, "refresh_reuse_grace_seconds", 60)
    first = await _login(env, "rt_grace")
    rotated = await _refresh(env, first)
    assert rotated.status_code == 200, rotated.text
    second = rotated.cookies.get("stone_refresh")
    assert second

    retry = await _refresh(env, first)
    assert retry.status_code == 409, retry.text
    assert retry.json()["code"] == "refresh_in_progress"
    assert retry.headers["Retry-After"] == "1"

    # The legitimate new token is still usable.
    still_valid = await _refresh(env, second)
    assert still_valid.status_code == 200, still_valid.text


async def test_logout_revokes_only_the_presented_family(env, create_user) -> None:
    await create_user("rt_logout", "password123")
    first = await _login(env, "rt_logout")
    second = await _login(env, "rt_logout")
    assert first != second

    env.client.cookies.set("stone_refresh", first)
    logout = await env.client.post("/api/v1/auth/logout")
    assert logout.status_code == 204

    assert (await _refresh(env, first)).status_code == 401
    # A different login session (family) is unaffected.
    assert (await _refresh(env, second)).status_code == 200


async def test_change_password_revokes_all_families(env, create_user) -> None:
    user = await create_user("rt_password", "password123")
    first = await _login(env, "rt_password")
    second = await _login(env, "rt_password")
    access = (
        await env.client.post(
            "/api/v1/auth/login",
            json={"username": "rt_password", "password": "password123"},
        )
    ).json()["accessToken"]

    changed = await env.client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {access}"},
        json={"oldPassword": "password123", "newPassword": "new-password-123"},
    )
    assert changed.status_code == 204, changed.text

    assert (await _refresh(env, first)).status_code == 401
    assert (await _refresh(env, second)).status_code == 401
    rows = await _rows(env, user.id)
    assert rows
    assert {row.revoked_reason for row in rows} == {"password_change"}

    assert await _login(env, "rt_password", "new-password-123")


async def test_disabled_account_revokes_family(env, create_user) -> None:
    user = await create_user("rt_disabled", "password123")
    cookie = await _login(env, "rt_disabled")
    await _set_user_status(env, user.id, "disabled")

    response = await _refresh(env, cookie)
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "account_disabled"

    rows = await _rows(env, user.id)
    assert rows[0].revoked_reason == "account_disabled"
    assert (await _refresh(env, cookie)).status_code == 401


async def test_refresh_survives_redis_outage(env, create_user) -> None:
    await create_user("rt_no_redis", "password123")
    cookie = await _login(env, "rt_no_redis")

    service = env.app.state.auth_service
    original_service = service.redis
    original_app = env.app.state.redis
    service.redis = _BrokenRedis()
    env.app.state.redis = _BrokenRedis()
    try:
        response = await _refresh(env, cookie)
    finally:
        service.redis = original_service
        env.app.state.redis = original_app

    assert response.status_code == 200, response.text
    assert (
        metrics.REGISTRY.get_sample_value(
            "stone_rate_limit_fail_open_total", {"scope": "refresh", "op": "check"}
        )
        or 0.0
    ) >= 1


async def test_refresh_is_rate_limited(env, create_user, monkeypatch) -> None:
    await create_user("rt_limited", "password123")
    monkeypatch.setattr(env.app.state.settings, "rate_limit_refresh_per_min", 2)
    cookie = await _login(env, "rt_limited")

    for _ in range(2):
        response = await _refresh(env, cookie)
        assert response.status_code == 200, response.text
        cookie = response.cookies.get("stone_refresh")
        assert cookie

    limited = await _refresh(env, cookie)
    assert limited.status_code == 429, limited.text
    assert limited.json()["code"] == "rate_limited"
    assert limited.headers["Retry-After"]


async def test_purge_expired_refresh_tokens_keeps_recent_history(env, create_user) -> None:
    user = await create_user("rt_purge", "password123")
    now = datetime.now(UTC)

    async with env.session_factory() as session:
        session.add_all(
            [
                RefreshToken(
                    jti=uuid4().hex + uuid4().hex,
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    family_id=uuid4(),
                    expires_at=now - timedelta(days=8),
                ),
                RefreshToken(
                    jti=uuid4().hex + uuid4().hex,
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    family_id=uuid4(),
                    expires_at=now + timedelta(days=1),
                    revoked_at=now - timedelta(days=8),
                    revoked_reason="logout",
                ),
                RefreshToken(
                    jti=uuid4().hex + uuid4().hex,
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    family_id=uuid4(),
                    expires_at=now - timedelta(days=1),
                ),
                RefreshToken(
                    jti=uuid4().hex + uuid4().hex,
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    family_id=uuid4(),
                    expires_at=now + timedelta(days=1),
                ),
            ]
        )
        await session.commit()

    purged = await purge_expired_refresh_tokens(env.app.state.uow_factory)
    assert purged == 2

    remaining = await _rows(env, user.id)
    assert len(remaining) == 2
    assert all(row.expires_at > now - timedelta(days=7) for row in remaining)
