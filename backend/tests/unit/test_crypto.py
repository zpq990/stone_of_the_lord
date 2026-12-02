from __future__ import annotations

from app.auth.apikeys import generate_api_key, hash_api_key, looks_like_api_key
from app.auth.crypto import hash_password, needs_rehash, sha256_hex, verify_password


def test_password_hash_roundtrip():
    password_hash = hash_password("correct horse battery staple")
    assert password_hash != "correct horse battery staple"
    assert verify_password(password_hash, "correct horse battery staple")
    assert not verify_password(password_hash, "wrong password")


def test_needs_rehash_on_garbage():
    assert needs_rehash("not-an-argon2-hash")


def test_api_key_uses_base62_after_prefix():
    material = generate_api_key()
    assert material.raw.startswith("sk-")
    assert len(material.key_prefix) == 11
    body = material.raw[len("sk-") :]
    assert len(body) == 43
    assert all(char.isalnum() for char in body)
    assert material.key_hash == sha256_hex(material.raw)
    assert material.key_hash == hash_api_key(material.raw)
    assert looks_like_api_key(material.raw)
