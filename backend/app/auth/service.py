"""Authentication core: passwords, JWT, refresh tokens and API keys."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, TypeVar, cast
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import WatchError
from sqlalchemy import select, tuple_

from app.auth.apikeys import (
    generate_api_key,
    hash_api_key,
    looks_like_api_key,
)
from app.auth.crypto import (
    hash_password,
    needs_rehash,
    verify_password,
)
from app.auth.models import ApiKey, User
from app.auth.tokens import (
    ACCESS_TOKEN_TYPE,
    SERVICE_TOKEN_TYPE,
    decode_token,
    encode_access_token,
    encode_service_token,
    new_refresh_token,
    refresh_jti,
)
from app.common import metrics
from app.common.audit import write_audit
from app.common.errors import (
    Forbidden,
    InvalidCredentials,
    NotFound,
    ServiceUnavailable,
    Unauthorized,
    ValidationError,
)
from app.common.ids import zero_uuid
from app.common.pagination import PageParams, decode_cursor, encode_cursor
from app.common.principal import Principal
from app.common.redis_errors import REDIS_IO_ERRORS
from app.common.scopes import (
    grantable_scopes_for_role,
    jwt_scopes_for_role,
)
from app.core.clock import Clock
from app.core.config import Settings
from app.core.keys import JwtKeys
from app.db.uow import UowFactory

logger = logging.getLogger(__name__)
T = TypeVar("T")

_WARNING_INTERVAL_SECONDS = 60.0
_last_warning: dict[str, float] = {}


def _warn_throttled(key: str, message: str) -> None:
    now = time.monotonic()
    if now - _last_warning.get(key, 0.0) < _WARNING_INTERVAL_SECONDS:
        return
    _last_warning[key] = now
    logger.warning(message, exc_info=True)


def _auth_unavailable() -> ServiceUnavailable:
    return ServiceUnavailable(
        "Authentication store is unavailable",
        code="auth_unavailable",
        details={"retryable": True},
        headers={"Retry-After": "1"},
    )


DEFAULT_SCOPES = ("sales:rw", "research:rw", "copywriting:rw", "video:rw")

REASON_INVALID = "invalid_token"
REASON_API_KEY_EXPIRED = "api_key_expired"
REASON_API_KEY_REVOKED = "api_key_revoked"
REASON_ACCOUNT_DISABLED = "account_disabled"


@dataclass(frozen=True)
class UserView:
    id: UUID
    username: str
    role: str
    tenant_id: UUID
    scopes: tuple[str, ...]


@dataclass(frozen=True)
class LoginResult:
    access_token: str
    expires_in: int
    user: UserView
    refresh_token: str


@dataclass(frozen=True)
class ApiKeyView:
    id: UUID
    name: str
    key_prefix: str
    scopes: tuple[str, ...]
    status: str
    expires_at: datetime
    last_used_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class ApiKeyCreated:
    view: ApiKeyView
    plaintext: str


@dataclass(frozen=True)
class ApiKeyPage:
    items: list[ApiKeyView]
    next_cursor: str | None
    has_more: bool


@dataclass(frozen=True)
class IntrospectResult:
    active: bool
    reason: str | None
    principal: Principal | None


_AUTH_RESULTS = frozenset(
    {REASON_INVALID, REASON_API_KEY_EXPIRED, REASON_API_KEY_REVOKED, REASON_ACCOUNT_DISABLED}
)


def _auth_result(result: IntrospectResult) -> str:
    if result.active:
        return "ok"
    reason = result.reason
    return reason if reason in _AUTH_RESULTS else REASON_INVALID


def _user_view(user: User, scopes: tuple[str, ...]) -> UserView:
    return UserView(
        id=user.id,
        username=user.username,
        role=user.role,
        tenant_id=user.tenant_id,
        scopes=scopes,
    )


def _api_key_view(api_key: ApiKey) -> ApiKeyView:
    return ApiKeyView(
        id=api_key.id,
        name=api_key.name,
        key_prefix=api_key.key_prefix,
        scopes=tuple(api_key.scopes),
        status=api_key.status,
        expires_at=api_key.expires_at,
        last_used_at=api_key.last_used_at,
        created_at=api_key.created_at,
    )


class AuthService:
    def __init__(
        self,
        settings: Settings,
        redis: Redis,
        uow_factory: UowFactory,
        clock: Clock,
        keys: JwtKeys,
    ) -> None:
        self.settings = settings
        self.redis = redis
        self._uow_factory = uow_factory
        self._clock = clock
        self._keys = keys

    # ---------- login / refresh / logout ----------

    async def login(
        self,
        username: str,
        password: str,
        *,
        ip: str | None,
        user_agent: str | None,
        trace_id: str | None,
    ) -> LoginResult:
        now = self._clock.now()
        async with self._uow_factory() as uow:
            user = (
                await uow.session.execute(select(User).where(User.username == username))
            ).scalar_one_or_none()
            if (
                user is None
                or user.status != "active"
                or not verify_password(user.password_hash, password)
            ):
                audit_tenant = (
                    user.tenant_id if user is not None else self.settings.default_tenant_id
                )
                write_audit(
                    uow.session,
                    tenant_id=audit_tenant,
                    user_id=user.id if user is not None else None,
                    action="login.failed",
                    trace_id=trace_id,
                    ip=ip,
                    user_agent=user_agent,
                    meta={"username": username},
                )
                await uow.commit()
                raise InvalidCredentials("Invalid username or password")

            if needs_rehash(user.password_hash):
                user.password_hash = hash_password(password)
            user.last_login_at = now
            scopes = jwt_scopes_for_role(user.role)
            access_token = encode_access_token(
                self._keys,
                user_id=user.id,
                tenant_id=user.tenant_id,
                role=user.role,
                scopes=scopes,
                username=user.username,
                issuer=self.settings.jwt_issuer,
                ttl_seconds=self.settings.access_token_ttl_seconds,
                now=now,
            )
            view = _user_view(user, scopes)
            refresh_raw, refresh_jti_value = new_refresh_token()
            await self._store_refresh(
                user_id=view.id,
                tenant_id=view.tenant_id,
                jti=refresh_jti_value,
                now=now,
                ip=ip,
                user_agent=user_agent,
            )
            write_audit(
                uow.session,
                tenant_id=user.tenant_id,
                user_id=user.id,
                action="login.success",
                trace_id=trace_id,
                ip=ip,
                user_agent=user_agent,
            )
            await uow.commit()

        return LoginResult(
            access_token=access_token,
            expires_in=self.settings.access_token_ttl_seconds,
            user=view,
            refresh_token=refresh_raw,
        )

    async def refresh(
        self,
        refresh_token: str,
        *,
        ip: str | None,
        user_agent: str | None,
        trace_id: str | None,
    ) -> LoginResult:
        now = self._clock.now()
        jti = refresh_jti(refresh_token)
        raw_value = await self._redis_required("refresh", self.redis.get(f"rt:{jti}"))
        if raw_value is None:
            raise Unauthorized("Refresh token is invalid", code=REASON_INVALID)

        try:
            stored = json.loads(raw_value)
            user_id = UUID(stored["user_id"])
            tenant_id = UUID(stored["tenant_id"])
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise Unauthorized("Refresh token is invalid", code=REASON_INVALID) from exc

        async with self._uow_factory() as uow:
            user = (
                await uow.session.execute(select(User).where(User.id == user_id))
            ).scalar_one_or_none()
            if user is None or user.status != "active":
                await self._delete_refresh(user_id, jti)
                raise Forbidden("Account is disabled", code=REASON_ACCOUNT_DISABLED)

            scopes = jwt_scopes_for_role(user.role)
            audit_tenant_id = user.tenant_id
            access_token = encode_access_token(
                self._keys,
                user_id=user.id,
                tenant_id=user.tenant_id,
                role=user.role,
                scopes=scopes,
                username=user.username,
                issuer=self.settings.jwt_issuer,
                ttl_seconds=self.settings.access_token_ttl_seconds,
                now=now,
            )
            view = _user_view(user, scopes)

        new_raw, new_jti = new_refresh_token()
        rotated = await self._rotate_refresh(
            user_id=user_id,
            old_jti=jti,
            new_jti=new_jti,
            value=self._refresh_value(
                user_id=user_id,
                tenant_id=tenant_id,
                now=now,
                ip=ip,
                user_agent=user_agent,
            ),
        )
        if not rotated:
            raise Unauthorized("Refresh token is invalid", code=REASON_INVALID)

        try:
            async with self._uow_factory() as uow:
                write_audit(
                    uow.session,
                    tenant_id=audit_tenant_id,
                    user_id=user_id,
                    action="refresh.rotated",
                    trace_id=trace_id,
                    ip=ip,
                    user_agent=user_agent,
                )
                await uow.commit()
        except Exception:  # pragma: no cover - rotation already succeeded
            _warn_throttled("refresh_audit", "refresh rotated but audit write failed")

        return LoginResult(
            access_token=access_token,
            expires_in=self.settings.access_token_ttl_seconds,
            user=view,
            refresh_token=new_raw,
        )

    async def logout(self, refresh_token: str) -> None:
        jti = refresh_jti(refresh_token)
        raw_value = await self._redis_best_effort("delete", self.redis.get(f"rt:{jti}"))
        if raw_value is None:
            return
        try:
            user_id = UUID(json.loads(raw_value)["user_id"])
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            return
        await self._delete_refresh(user_id, jti)

    async def change_password(
        self,
        principal: Principal,
        old_password: str,
        new_password: str,
        *,
        trace_id: str | None,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        if len(new_password) < 8:
            raise ValidationError("Password too short", details={"newPassword": "min length is 8"})
        async with self._uow_factory() as uow:
            user = (
                await uow.session.execute(select(User).where(User.id == principal.user_id))
            ).scalar_one_or_none()
            if user is None:
                raise NotFound("User not found")
            if not verify_password(user.password_hash, old_password):
                raise InvalidCredentials("Old password is incorrect")
            user.password_hash = hash_password(new_password)
            write_audit(
                uow.session,
                tenant_id=user.tenant_id,
                user_id=user.id,
                action="password.changed",
                trace_id=trace_id,
                ip=ip,
                user_agent=user_agent,
            )
            await uow.commit()
        await self.revoke_all_refresh(principal.user_id)

    # ---------- API keys ----------

    async def create_api_key(
        self,
        principal: Principal,
        *,
        name: str,
        scopes: list[str] | None,
        trace_id: str | None,
    ) -> ApiKeyCreated:
        requested = tuple(scopes or DEFAULT_SCOPES)
        grantable = grantable_scopes_for_role(principal.role)
        if not set(requested).issubset(grantable):
            raise Forbidden(
                "Requested scopes exceed your grant",
                details={"grantable": sorted(grantable)},
            )
        now = self._clock.now()
        material = generate_api_key()
        api_key = ApiKey(
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            name=name,
            key_prefix=material.key_prefix,
            key_hash=material.key_hash,
            scopes=sorted(set(requested)),
            status="active",
            expires_at=now + timedelta(days=self.settings.api_key_ttl_days),
        )
        async with self._uow_factory() as uow:
            uow.session.add(api_key)
            await uow.session.flush()
            await uow.session.refresh(api_key)
            write_audit(
                uow.session,
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
                action="apikey.created",
                target_type="api_key",
                target_id=api_key.id,
                trace_id=trace_id,
            )
            await uow.commit()
            view = _api_key_view(api_key)
        return ApiKeyCreated(view=view, plaintext=material.raw)

    async def list_api_keys(self, principal: Principal, page: PageParams) -> ApiKeyPage:
        async with self._uow_factory() as uow:
            stmt = select(ApiKey).where(
                ApiKey.tenant_id == principal.tenant_id,
                ApiKey.user_id == principal.user_id,
            )
            if page.cursor:
                cursor_created, cursor_id = decode_cursor(page.cursor)
                stmt = stmt.where(
                    tuple_(ApiKey.created_at, ApiKey.id) < (cursor_created, cursor_id)
                )
            stmt = stmt.order_by(ApiKey.created_at.desc(), ApiKey.id.desc()).limit(page.limit + 1)
            keys = list((await uow.session.execute(stmt)).scalars().all())
            has_more = len(keys) > page.limit
            keys = keys[: page.limit]
            items = [_api_key_view(key) for key in keys]
            next_cursor = None
            if has_more and keys:
                next_cursor = encode_cursor(keys[-1].created_at, keys[-1].id)
            return ApiKeyPage(items=items, next_cursor=next_cursor, has_more=has_more)

    async def revoke_api_key(
        self,
        principal: Principal,
        key_id: UUID,
        *,
        trace_id: str | None,
    ) -> None:
        async with self._uow_factory() as uow:
            api_key = await self._get_owned_key(uow.session, principal, key_id)
            api_key.status = "revoked"
            write_audit(
                uow.session,
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
                action="apikey.revoked",
                target_type="api_key",
                target_id=api_key.id,
                trace_id=trace_id,
            )
            key_hash = api_key.key_hash
            await uow.commit()
        await self.redis.delete(f"apikey:{key_hash}")

    async def rotate_api_key(
        self,
        principal: Principal,
        key_id: UUID,
        *,
        trace_id: str | None,
    ) -> ApiKeyCreated:
        now = self._clock.now()
        material = generate_api_key()
        async with self._uow_factory() as uow:
            old_key = await self._get_owned_key(uow.session, principal, key_id)
            old_key.status = "revoked"
            old_hash = old_key.key_hash
            new_key = ApiKey(
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
                name=old_key.name,
                key_prefix=material.key_prefix,
                key_hash=material.key_hash,
                scopes=list(old_key.scopes),
                status="active",
                expires_at=now + timedelta(days=self.settings.api_key_ttl_days),
            )
            uow.session.add(new_key)
            await uow.session.flush()
            await uow.session.refresh(new_key)
            write_audit(
                uow.session,
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
                action="apikey.rotated",
                target_type="api_key",
                target_id=new_key.id,
                trace_id=trace_id,
                meta={"previousKeyId": str(old_key.id)},
            )
            await uow.commit()
            view = _api_key_view(new_key)
        await self.redis.delete(f"apikey:{old_hash}")
        return ApiKeyCreated(view=view, plaintext=material.raw)

    # ---------- introspection ----------

    async def introspect(self, token: str) -> IntrospectResult:
        method = "api_key" if looks_like_api_key(token) else "jwt"
        started = time.monotonic()
        try:
            if method == "api_key":
                result = await self._introspect_api_key(token)
            else:
                result = self._introspect_jwt(token)
        except Exception:
            metrics.AUTH_DURATION.labels(method=method).observe(time.monotonic() - started)
            metrics.AUTH_ATTEMPTS.labels(method=method, result="error").inc()
            raise
        metrics.AUTH_DURATION.labels(method=method).observe(time.monotonic() - started)
        metrics.AUTH_ATTEMPTS.labels(method=method, result=_auth_result(result)).inc()
        return result

    async def authenticate(self, token: str) -> Principal:
        result = await self.introspect(token)
        if result.active and result.principal is not None:
            return result.principal
        if result.reason == REASON_ACCOUNT_DISABLED:
            raise Forbidden("Account is disabled", code=REASON_ACCOUNT_DISABLED)
        if result.reason == REASON_API_KEY_EXPIRED:
            raise Unauthorized("API Key has expired", code=REASON_API_KEY_EXPIRED)
        if result.reason == REASON_API_KEY_REVOKED:
            raise Unauthorized("API Key has been revoked", code=REASON_API_KEY_REVOKED)
        raise Unauthorized("Invalid token", code=REASON_INVALID)

    async def issue_service_token(self, service_id: str) -> tuple[str, int]:
        token = encode_service_token(
            self._keys,
            service_id=service_id,
            issuer=self.settings.jwt_issuer,
            ttl_seconds=self.settings.service_token_ttl_seconds,
            now=self._clock.now(),
        )
        return token, self.settings.service_token_ttl_seconds

    def _introspect_jwt(self, token: str) -> IntrospectResult:
        try:
            decoded = decode_token(token, self._keys, self.settings.jwt_issuer)
        except Exception:
            return IntrospectResult(False, REASON_INVALID, None)

        claims = decoded.claims
        token_type = decoded.token_type
        if token_type == SERVICE_TOKEN_TYPE:
            principal = Principal(
                user_id=zero_uuid(),
                tenant_id=zero_uuid(),
                role="service",
                scopes=("admin:*",),
                token_type="service",
                subject=decoded.subject,
            )
            return IntrospectResult(True, None, principal)
        if token_type != ACCESS_TOKEN_TYPE:
            return IntrospectResult(False, REASON_INVALID, None)

        try:
            user_id = UUID(str(claims["sub"]))
            tenant_id = UUID(str(claims.get("tenant_id", zero_uuid())))
            role = str(claims.get("role", "user"))
            scopes = tuple(str(scope) for scope in claims.get("scopes", []))
        except (ValueError, KeyError, TypeError):
            return IntrospectResult(False, REASON_INVALID, None)

        principal = Principal(
            user_id=user_id,
            tenant_id=tenant_id,
            role=role,
            scopes=scopes,
            token_type="access",
            subject=str(claims["sub"]),
            username=claims.get("username"),
        )
        return IntrospectResult(True, None, principal)

    async def _introspect_api_key(self, token: str) -> IntrospectResult:
        now = self._clock.now()
        key_hash = hash_api_key(token)
        cache_key = f"apikey:{key_hash}"
        cache_timeout = self.settings.auth_api_key_cache_timeout_seconds
        cache_failed = False
        try:
            cached = await asyncio.wait_for(self.redis.get(cache_key), timeout=cache_timeout)
        except Exception:
            cached = None
            cache_failed = True
            metrics.AUTH_API_KEY_CACHE.labels(result="error").inc()
            _warn_throttled(
                "apikey_cache_read",
                "api key cache read failed; falling back to database",
            )
        if cached:
            try:
                data = json.loads(cached)
                if datetime.fromisoformat(data["expires_at"]) <= now:
                    try:
                        await asyncio.wait_for(self.redis.delete(cache_key), timeout=cache_timeout)
                    except Exception:
                        _warn_throttled(
                            "apikey_cache_delete",
                            "api key cache delete failed for expired entry",
                        )
                    metrics.AUTH_API_KEY_CACHE.labels(result="expired").inc()
                    return IntrospectResult(False, REASON_API_KEY_EXPIRED, None)
                principal = Principal(
                    user_id=UUID(data["user_id"]),
                    tenant_id=UUID(data["tenant_id"]),
                    role=data["role"],
                    scopes=tuple(data["scopes"]),
                    token_type="apikey",
                    username=data.get("username"),
                    key_id=UUID(data["key_id"]),
                )
                metrics.AUTH_API_KEY_CACHE.labels(result="hit").inc()
                return IntrospectResult(True, None, principal)
            except (ValueError, KeyError, TypeError, json.JSONDecodeError):
                try:
                    await asyncio.wait_for(self.redis.delete(cache_key), timeout=cache_timeout)
                except Exception:
                    _warn_throttled(
                        "apikey_cache_delete",
                        "api key cache delete failed for corrupt entry",
                    )
                metrics.AUTH_API_KEY_CACHE.labels(result="corrupt").inc()
        elif not cache_failed:
            metrics.AUTH_API_KEY_CACHE.labels(result="miss").inc()

        async with self._uow_factory() as uow:
            row = (
                await uow.session.execute(
                    select(ApiKey, User)
                    .join(User, ApiKey.user_id == User.id)
                    .where(ApiKey.key_hash == key_hash)
                )
            ).first()
            if row is None:
                return IntrospectResult(False, REASON_INVALID, None)
            api_key, user = row
            if api_key.status != "active":
                return IntrospectResult(False, REASON_API_KEY_REVOKED, None)
            if api_key.expires_at <= now:
                return IntrospectResult(False, REASON_API_KEY_EXPIRED, None)
            if user.status != "active":
                return IntrospectResult(False, REASON_ACCOUNT_DISABLED, None)

            principal = Principal(
                user_id=user.id,
                tenant_id=api_key.tenant_id,
                role=user.role,
                scopes=tuple(api_key.scopes),
                token_type="apikey",
                username=user.username,
                key_id=api_key.id,
            )
            touched = False
            try:
                touched = bool(
                    await asyncio.wait_for(
                        self.redis.set(f"apikey:lu:{api_key.id}", "1", nx=True, ex=60),
                        timeout=cache_timeout,
                    )
                )
            except Exception:
                _warn_throttled(
                    "apikey_last_used",
                    "api key last-used marker failed; continuing without update",
                )
            if touched:
                api_key.last_used_at = now
                await uow.commit()

        try:
            await asyncio.wait_for(
                self.redis.set(
                    cache_key,
                    json.dumps(
                        {
                            "user_id": str(principal.user_id),
                            "tenant_id": str(principal.tenant_id),
                            "role": principal.role,
                            "scopes": list(principal.scopes),
                            "key_id": str(api_key.id),
                            "username": principal.username,
                            "expires_at": api_key.expires_at.isoformat(),
                        }
                    ),
                    ex=60,
                ),
                timeout=cache_timeout,
            )
        except Exception:
            _warn_throttled(
                "apikey_cache_write",
                "api key cache write failed; continuing without cache",
            )
        return IntrospectResult(True, None, principal)

    # ---------- helpers ----------

    async def _redis_required(self, op: str, awaitable: Awaitable[T]) -> T:
        try:
            return await asyncio.wait_for(
                awaitable,
                timeout=self.settings.redis_operation_timeout_seconds,
            )
        except REDIS_IO_ERRORS:
            metrics.REDIS_DEGRADED.labels(component="auth", op=op).inc()
            _warn_throttled(f"auth_redis_{op}", f"auth redis {op} failed; returning 503")
            raise _auth_unavailable() from None

    async def _redis_best_effort(self, op: str, awaitable: Awaitable[T]) -> T | None:
        try:
            return await asyncio.wait_for(
                awaitable,
                timeout=self.settings.redis_operation_timeout_seconds,
            )
        except REDIS_IO_ERRORS:
            metrics.REDIS_DEGRADED.labels(component="auth", op=op).inc()
            _warn_throttled(f"auth_redis_{op}", f"auth redis {op} failed; continuing")
            return None

    def _refresh_value(
        self,
        *,
        user_id: UUID,
        tenant_id: UUID,
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> str:
        ttl = self.settings.refresh_token_ttl_seconds
        return json.dumps(
            {
                "user_id": str(user_id),
                "tenant_id": str(tenant_id),
                "created_at": now.isoformat(),
                "expires_at": (now + timedelta(seconds=ttl)).isoformat(),
                "ip": ip,
                "user_agent": user_agent,
            }
        )

    async def _store_refresh(
        self,
        *,
        user_id: UUID,
        tenant_id: UUID,
        jti: str,
        now: datetime,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        ttl = self.settings.refresh_token_ttl_seconds
        value = self._refresh_value(
            user_id=user_id,
            tenant_id=tenant_id,
            now=now,
            ip=ip,
            user_agent=user_agent,
        )

        async def _execute() -> None:
            pipe = self.redis.pipeline()
            pipe.set(f"rt:{jti}", value, ex=ttl)
            pipe.sadd(f"rt:u:{user_id}", jti)
            pipe.expire(f"rt:u:{user_id}", ttl)
            await pipe.execute()

        await self._redis_required("store", _execute())

    async def _rotate_refresh(
        self,
        *,
        user_id: UUID,
        old_jti: str,
        new_jti: str,
        value: str,
    ) -> bool:
        ttl = self.settings.refresh_token_ttl_seconds
        old_key = f"rt:{old_jti}"
        new_key = f"rt:{new_jti}"
        index = f"rt:u:{user_id}"

        async def _execute() -> bool:
            async with self.redis.pipeline(transaction=True) as pipe:
                await pipe.watch(old_key)
                current = await pipe.get(old_key)
                if current is None:
                    await pipe.unwatch()  # type: ignore[no-untyped-call]
                    return False
                pipe.multi()  # type: ignore[no-untyped-call]
                pipe.delete(old_key)
                pipe.set(new_key, value, ex=ttl)
                pipe.srem(index, old_jti)
                pipe.sadd(index, new_jti)
                pipe.expire(index, ttl)
                await pipe.execute()
                return True

        try:
            return await self._redis_required("refresh", _execute())
        except WatchError:
            return False

    async def _delete_refresh(self, user_id: UUID, jti: str) -> None:
        async def _execute() -> None:
            pipe = self.redis.pipeline()
            pipe.delete(f"rt:{jti}")
            pipe.srem(f"rt:u:{user_id}", jti)
            await pipe.execute()

        await self._redis_best_effort("delete", _execute())

    async def revoke_all_refresh(self, user_id: UUID) -> None:
        async def _execute() -> None:
            key = f"rt:u:{user_id}"
            members = await self.redis.smembers(key)
            if members:
                pipe = self.redis.pipeline()
                for member in members:
                    member_id = member.decode() if isinstance(member, bytes) else str(member)
                    pipe.delete(f"rt:{member_id}")
                pipe.delete(key)
                await pipe.execute()

        await self._redis_best_effort("revoke", _execute())

    async def _get_owned_key(self, session: Any, principal: Principal, key_id: UUID) -> ApiKey:
        api_key = (
            await session.execute(
                select(ApiKey).where(
                    ApiKey.id == key_id,
                    ApiKey.user_id == principal.user_id,
                    ApiKey.tenant_id == principal.tenant_id,
                )
            )
        ).scalar_one_or_none()
        if api_key is None:
            raise NotFound("API Key not found")
        return cast(ApiKey, api_key)


__all__ = [
    "ApiKeyCreated",
    "ApiKeyPage",
    "ApiKeyView",
    "AuthService",
    "LoginResult",
    "UserView",
]
