"""Authentication dependencies for FastAPI routes."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, cast
from uuid import UUID

from fastapi import Depends, Header, Request
from redis.asyncio import Redis

from app.auth.service import AuthService
from app.common import metrics
from app.common.deps import get_redis, get_settings_dep
from app.common.errors import Forbidden, ServiceUnavailable, Unauthorized
from app.common.principal import Principal
from app.common.rate_limit import check_rate_limit
from app.core.config import Settings


def get_auth_service(request: Request) -> AuthService:
    service = getattr(request.app.state, "auth_service", None)
    if service is None:
        raise ServiceUnavailable(
            "Authentication is not configured; run backend/scripts/gen_jwt_keys.py"
        )
    return cast(AuthService, service)


def extract_token(request: Request) -> str:
    authorization = request.headers.get("Authorization")
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token:
            return token
    api_key = request.headers.get("X-API-Key")
    if api_key:
        return api_key
    metrics.AUTH_ATTEMPTS.labels(method="none", result="missing").inc()
    raise Unauthorized("Missing credentials", code="invalid_token")


async def get_principal(
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> Principal:
    token = extract_token(request)
    principal = await service.authenticate(token)
    if principal.is_service:
        raise Forbidden(
            "Service tokens cannot access user routes",
            details={"reason": "service_principal"},
        )
    await check_rate_limit(
        redis,
        key=f"rl:auth:{principal.user_id}",
        limit=settings.rate_limit_auth_per_min,
        scope="auth",
        failure_policy="fail_open",
        timeout_seconds=settings.rate_limit_redis_timeout_seconds,
    )
    return principal


def require_scopes(*needed: str) -> Callable[..., Awaitable[Principal]]:
    async def dependency(
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> Principal:
        if not principal.has_scopes(needed):
            raise Forbidden(
                "Insufficient scope",
                details={"required": list(needed), "granted": list(principal.scopes)},
            )
        return principal

    return dependency


def require_any_scope(*needed: str) -> Callable[..., Awaitable[Principal]]:
    async def dependency(
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> Principal:
        if not any(principal.has_scopes((scope,)) for scope in needed):
            raise Forbidden(
                "Insufficient scope",
                details={"requiredAny": list(needed), "granted": list(principal.scopes)},
            )
        return principal

    return dependency


async def require_service_jwt(
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Principal:
    token = extract_token(request)
    result = await service.introspect(token)
    if not result.active or result.principal is None or result.principal.token_type != "service":
        raise Unauthorized("Service token required", code="invalid_token")
    return result.principal


async def get_user_context(
    x_user_id: Annotated[UUID, Header(alias="X-User-Id")],
    x_tenant_id: Annotated[UUID, Header(alias="X-Tenant-Id")],
) -> tuple[UUID, UUID]:
    return x_user_id, x_tenant_id


def get_refresh_cookie(request: Request, cookie_name: str = "stone_refresh") -> str | None:
    return request.cookies.get(cookie_name)
