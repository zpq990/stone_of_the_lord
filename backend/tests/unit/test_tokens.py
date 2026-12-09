from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.auth.tokens import (
    decode_token,
    encode_access_token,
    encode_service_token,
    new_refresh_token,
    refresh_jti,
)
from app.core.keys import generate_keys


@pytest.fixture
def keys(tmp_path):
    return generate_keys(tmp_path / "private.pem", tmp_path / "public.pem")


def test_access_token_roundtrip(keys):
    now = datetime.now(UTC)
    user_id = uuid4()
    tenant_id = uuid4()
    token = encode_access_token(
        keys,
        user_id=user_id,
        tenant_id=tenant_id,
        role="user",
        scopes=("sales:rw",),
        username="alice",
        issuer="stone",
        ttl_seconds=900,
        now=now,
    )
    decoded = decode_token(token, keys, "stone")
    assert decoded.claims["sub"] == str(user_id)
    assert decoded.claims["tenant_id"] == str(tenant_id)
    assert decoded.claims["scopes"] == ["sales:rw"]
    assert decoded.claims["token_type"] == "access"


def test_expired_access_token_rejected(keys):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    token = encode_access_token(
        keys,
        user_id=uuid4(),
        tenant_id=uuid4(),
        role="user",
        scopes=(),
        username="alice",
        issuer="stone",
        ttl_seconds=1,
        now=now - timedelta(seconds=10),
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(token, keys, "stone")


def test_service_token_type(keys):
    token = encode_service_token(
        keys, service_id="gateway", issuer="stone", ttl_seconds=60, now=datetime.now(UTC)
    )
    decoded = decode_token(token, keys, "stone")
    assert decoded.token_type == "service"
    assert decoded.subject == "gateway"
    assert decoded.claims["scopes"] == ["service:internal"]


def test_refresh_token_hash_is_stable():
    raw, jti = new_refresh_token()
    assert jti == refresh_jti(raw)
    assert len(jti) == 64
