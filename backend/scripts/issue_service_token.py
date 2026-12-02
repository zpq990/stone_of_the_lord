"""Issue a short-lived service JWT for internal endpoints."""

from __future__ import annotations

import argparse

from app.auth.tokens import encode_service_token
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.keys import load_keys


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Issue a service JWT")
    parser.add_argument("--service-id", default="internal")
    args = parser.parse_args()

    keys = load_keys(settings.jwt_private_key_path, settings.jwt_public_key_path)
    token = encode_service_token(
        keys,
        service_id=args.service_id,
        issuer=settings.jwt_issuer,
        ttl_seconds=settings.service_token_ttl_seconds,
        now=SystemClock().now(),
    )
    print(token)
    print(f"expires_in={settings.service_token_ttl_seconds}s", file=__import__("sys").stderr)


if __name__ == "__main__":
    main()
