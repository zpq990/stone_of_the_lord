"""Seed the first admin account (idempotent)."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os

from sqlalchemy import select

from app.auth.crypto import hash_password
from app.auth.models import User
from app.core.config import get_settings
from app.db.session import create_engine, create_session_factory


async def _seed(username: str, password: str, role: str) -> None:
    settings = get_settings()
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            existing = (
                await session.execute(select(User).where(User.username == username))
            ).scalar_one_or_none()
            if existing is not None:
                print(f"user already exists: id={existing.id} username={existing.username}")
                return
            user = User(
                tenant_id=settings.default_tenant_id,
                username=username,
                password_hash=hash_password(password),
                role=role,
                status="active",
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
            print(f"created user: id={user.id} username={user.username} role={user.role}")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the first admin account")
    parser.add_argument("--username", required=True)
    parser.add_argument("--role", default="admin", choices=["admin", "user"])
    args = parser.parse_args()

    password = os.environ.get("STONE_ADMIN_PASSWORD")
    if not password:
        password = getpass.getpass("Password: ")
    if len(password) < 8:
        raise SystemExit("password must be at least 8 characters")

    asyncio.run(_seed(args.username, password, args.role))


if __name__ == "__main__":
    main()
