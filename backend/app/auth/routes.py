"""Auth, account and API-key HTTP routes."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from redis.asyncio import Redis

from app.auth.deps import (
    get_auth_service,
    get_principal,
    require_scopes,
    require_service_jwt,
)
from app.auth.schemas import (
    ApiKeyCreatedView,
    ApiKeyCreateRequest,
    ApiKeyListResponse,
    ApiKeyView,
    ChangePasswordRequest,
    IntrospectRequest,
    IntrospectResponse,
    LoginRequest,
    LoginResponse,
    UserInfo,
)
from app.auth.service import AuthService
from app.common.deps import get_redis, get_settings_dep
from app.common.errors import AppError, Unauthorized, get_trace_id
from app.common.pagination import PageParams, page_params
from app.common.principal import Principal
from app.common.rate_limit import check_rate_limit
from app.core.config import Settings

REFRESH_COOKIE = "stone_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def _normalize_origin(value: str) -> str | None:
    raw = value.strip()
    if not raw or raw.lower() == "null":
        return None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    if not scheme or not netloc:
        return None
    if scheme == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]
    elif scheme == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]
    return f"{scheme}://{netloc}"


def _validate_origin(request: Request, settings: Settings) -> None:
    """Reject browser requests whose Origin is not in the configured allowlist.

    Missing Origin is allowed for CLI/non-browser clients. A wildcard origin is
    not accepted for cookie-authenticated endpoints.
    """
    origin = request.headers.get("origin")
    if origin is None:
        return
    normalized = _normalize_origin(origin)
    allowed = {
        value for value in (_normalize_origin(item) for item in settings.cors_origin_list) if value
    }
    if normalized is None or normalized not in allowed:
        raise AppError(
            "Origin is not allowed",
            code="invalid_origin",
            status_code=403,
        )


router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
apikeys_router = APIRouter(prefix="/api/v1/apikeys", tags=["apikeys"])
internal_router = APIRouter(prefix="/internal/auth", tags=["internal"])


def _set_refresh_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=token,
        max_age=settings.refresh_token_ttl_seconds,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path=REFRESH_COOKIE_PATH,
    )


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _user_info(principal: Principal) -> UserInfo:
    return UserInfo(
        id=principal.user_id,
        username=principal.username or "",
        role=principal.role,
        scopes=list(principal.scopes),
    )


@router.post("/login", response_model=LoginResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> LoginResponse:
    _validate_origin(request, settings)
    ip = _client_ip(request)
    await check_rate_limit(
        redis,
        key=f"rl:login:{ip}:{payload.username}",
        limit=settings.rate_limit_login_per_min,
        scope="login",
        failure_policy="fail_closed",
        timeout_seconds=settings.rate_limit_redis_timeout_seconds,
    )
    result = await service.login(
        payload.username,
        payload.password,
        ip=ip,
        user_agent=request.headers.get("User-Agent"),
        trace_id=get_trace_id(request),
    )
    _set_refresh_cookie(response, result.refresh_token, settings)
    return LoginResponse(
        access_token=result.access_token,
        expires_in=result.expires_in,
        user=UserInfo.model_validate(result.user),
    )


@router.post("/refresh", response_model=LoginResponse)
async def refresh(
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> LoginResponse:
    _validate_origin(request, settings)
    ip = _client_ip(request)
    # Fail-open: refresh no longer depends on Redis for the token store, so a
    # Redis outage must not turn a valid session into a 503.
    await check_rate_limit(
        redis,
        key=f"rl:refresh:{ip}",
        limit=settings.rate_limit_refresh_per_min,
        scope="refresh",
        failure_policy="fail_open",
        timeout_seconds=settings.rate_limit_redis_timeout_seconds,
    )
    refresh_token = request.cookies.get(REFRESH_COOKIE)
    if not refresh_token:
        raise Unauthorized("Missing refresh token", code="invalid_token")
    result = await service.refresh(
        refresh_token,
        ip=ip,
        user_agent=request.headers.get("User-Agent"),
        trace_id=get_trace_id(request),
    )
    _set_refresh_cookie(response, result.refresh_token, settings)
    return LoginResponse(
        access_token=result.access_token,
        expires_in=result.expires_in,
        user=UserInfo.model_validate(result.user),
    )


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> Response:
    _validate_origin(request, settings)
    refresh_token = request.cookies.get(REFRESH_COOKIE)
    if refresh_token:
        await service.logout(refresh_token)
    response = Response(status_code=204)
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
    return response


@router.get("/me", response_model=UserInfo)
async def me(
    principal: Annotated[Principal, Depends(get_principal)],
) -> UserInfo:
    return _user_info(principal)


@router.post("/change-password", status_code=204)
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    principal: Annotated[Principal, Depends(require_scopes("account:rw"))],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    await service.change_password(
        principal,
        payload.old_password,
        payload.new_password,
        trace_id=get_trace_id(request),
        ip=_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    return Response(status_code=204)


@apikeys_router.post("", response_model=ApiKeyCreatedView, status_code=201)
async def create_api_key(
    payload: ApiKeyCreateRequest,
    request: Request,
    principal: Annotated[Principal, Depends(require_scopes("account:rw"))],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ApiKeyCreatedView:
    created = await service.create_api_key(
        principal,
        name=payload.name,
        scopes=payload.scopes,
        trace_id=get_trace_id(request),
    )
    view = ApiKeyView.model_validate(created.view)
    return ApiKeyCreatedView(**view.model_dump(), plaintext=created.plaintext)


@apikeys_router.get("", response_model=ApiKeyListResponse)
async def list_api_keys(
    principal: Annotated[Principal, Depends(require_scopes("account:rw"))],
    service: Annotated[AuthService, Depends(get_auth_service)],
    page: Annotated[PageParams, Depends(page_params)],
) -> ApiKeyListResponse:
    result = await service.list_api_keys(principal, page)
    return ApiKeyListResponse(
        items=[ApiKeyView.model_validate(item) for item in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


@apikeys_router.post("/{key_id}/revoke", status_code=204)
async def revoke_api_key(
    key_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_scopes("account:rw"))],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    await service.revoke_api_key(principal, key_id, trace_id=get_trace_id(request))
    return Response(status_code=204)


@apikeys_router.post("/{key_id}/rotate", response_model=ApiKeyCreatedView)
async def rotate_api_key(
    key_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_scopes("account:rw"))],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ApiKeyCreatedView:
    created = await service.rotate_api_key(principal, key_id, trace_id=get_trace_id(request))
    view = ApiKeyView.model_validate(created.view)
    return ApiKeyCreatedView(**view.model_dump(), plaintext=created.plaintext)


@internal_router.post("/introspect", response_model=IntrospectResponse)
async def introspect(
    payload: IntrospectRequest,
    principal: Annotated[Principal, Depends(require_service_jwt)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> IntrospectResponse:
    result = await service.introspect(payload.token)
    active_principal = result.principal
    return IntrospectResponse(
        active=result.active,
        sub=active_principal.subject if active_principal else None,
        tenant_id=str(active_principal.tenant_id) if active_principal else None,
        role=active_principal.role if active_principal else None,
        scopes=list(active_principal.scopes) if active_principal else [],
        token_type=active_principal.token_type if active_principal else None,
        reason=result.reason,
    )
