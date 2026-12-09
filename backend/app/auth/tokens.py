"""JWT access/service tokens and opaque refresh tokens."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt

from app.auth.crypto import random_base62, sha256_hex
from app.common.scopes import SERVICE_INTERNAL
from app.core.keys import JwtKeys

ALGORITHM = "RS256"
ACCESS_TOKEN_TYPE = "access"
SERVICE_TOKEN_TYPE = "service"


@dataclass(frozen=True)
class DecodedToken:
    claims: dict[str, Any]

    @property
    def token_type(self) -> str:
        return str(self.claims.get("token_type", ""))

    @property
    def subject(self) -> str:
        return str(self.claims.get("sub", ""))


def encode_access_token(
    keys: JwtKeys,
    *,
    user_id: UUID,
    tenant_id: UUID,
    role: str,
    scopes: tuple[str, ...] | list[str],
    username: str | None,
    issuer: str,
    ttl_seconds: int,
    now: datetime,
) -> str:
    issued_at = int(now.timestamp())
    claims = {
        "iss": issuer,
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "role": role,
        "username": username,
        "scopes": list(scopes),
        "token_type": ACCESS_TOKEN_TYPE,
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
        "jti": uuid4().hex,
    }
    return jwt.encode(claims, keys.private_pem, algorithm=ALGORITHM, headers={"kid": keys.key_id})


def encode_service_token(
    keys: JwtKeys,
    *,
    service_id: str,
    issuer: str,
    ttl_seconds: int,
    now: datetime,
) -> str:
    issued_at = int(now.timestamp())
    claims = {
        "iss": issuer,
        "sub": service_id,
        "tenant_id": "00000000-0000-0000-0000-000000000000",
        "role": "service",
        "scopes": [SERVICE_INTERNAL],
        "token_type": SERVICE_TOKEN_TYPE,
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
        "jti": uuid4().hex,
    }
    return jwt.encode(claims, keys.private_pem, algorithm=ALGORITHM, headers={"kid": keys.key_id})


def decode_token(token: str, keys: JwtKeys, issuer: str) -> DecodedToken:
    claims = jwt.decode(
        token,
        keys.public_pem,
        algorithms=[ALGORITHM],
        issuer=issuer,
        options={"require": ["exp", "iat", "sub", "jti"], "verify_aud": False},
    )
    return DecodedToken(claims=claims)


def new_refresh_token() -> tuple[str, str]:
    raw = random_base62(64)
    return raw, sha256_hex(raw)


def refresh_jti(raw: str) -> str:
    return sha256_hex(raw)


def refresh_expiry(now: datetime, ttl_seconds: int) -> datetime:
    return now + timedelta(seconds=ttl_seconds)
