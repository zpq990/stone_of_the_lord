"""Generate RS256 key pair for JWT signing."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.core.config import get_settings
from app.core.keys import generate_keys


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Generate JWT RS256 key pair")
    parser.add_argument("--out", type=Path, default=None, help="Output directory")
    parser.add_argument("--force", action="store_true", help="Overwrite existing keys")
    args = parser.parse_args()

    if args.out is not None:
        private_path = args.out / "jwt_private.pem"
        public_path = args.out / "jwt_public.pem"
    else:
        private_path = settings.jwt_private_key_path
        public_path = settings.jwt_public_key_path

    keys = generate_keys(private_path, public_path, force=args.force)
    print(f"private_key={private_path}")
    print(f"public_key={public_path}")
    print(f"key_id={keys.key_id}")


if __name__ == "__main__":
    main()
