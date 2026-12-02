"""Key loading/generation for RS256 JWT signing."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


@dataclass(frozen=True)
class JwtKeys:
    private_pem: bytes
    public_pem: bytes
    key_id: str


def _fingerprint(public_pem: bytes) -> str:
    return hashlib.sha256(public_pem).hexdigest()[:16]


def load_keys(private_path: Path, public_path: Path) -> JwtKeys:
    private_pem = private_path.read_bytes()
    public_pem = public_path.read_bytes()
    return JwtKeys(
        private_pem=private_pem,
        public_pem=public_pem,
        key_id=_fingerprint(public_pem),
    )


def generate_keys(
    private_path: Path,
    public_path: Path,
    *,
    force: bool = False,
) -> JwtKeys:
    if private_path.exists() and not force:
        if not public_path.exists():
            raise FileExistsError(
                f"{private_path} exists but {public_path} is missing; use --force to regenerate"
            )
        return load_keys(private_path, public_path)

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    private_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    private_path.write_bytes(private_pem)
    public_path.write_bytes(public_pem)
    try:
        private_path.chmod(0o600)
        public_path.chmod(0o644)
    except OSError:  # pragma: no cover - Windows may ignore POSIX modes
        pass
    return JwtKeys(
        private_pem=private_pem,
        public_pem=public_pem,
        key_id=_fingerprint(public_pem),
    )
