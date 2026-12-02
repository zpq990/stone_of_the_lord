"""API Key format, hashing and prefix rules."""

from __future__ import annotations

from dataclasses import dataclass

from app.auth.crypto import random_base62, sha256_hex

API_KEY_PREFIX = "sk-"
API_KEY_BODY_LENGTH = 43
KEY_PREFIX_LENGTH = 8


@dataclass(frozen=True)
class ApiKeyMaterial:
    raw: str
    key_hash: str
    key_prefix: str


def generate_api_key() -> ApiKeyMaterial:
    body = random_base62(API_KEY_BODY_LENGTH)
    raw = f"{API_KEY_PREFIX}{body}"
    return ApiKeyMaterial(
        raw=raw,
        key_hash=sha256_hex(raw),
        key_prefix=raw[: len(API_KEY_PREFIX) + KEY_PREFIX_LENGTH],
    )


def hash_api_key(raw: str) -> str:
    return sha256_hex(raw)


def looks_like_api_key(token: str) -> bool:
    return token.startswith(API_KEY_PREFIX)
