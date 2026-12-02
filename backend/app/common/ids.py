"""UUID helpers."""

from __future__ import annotations

from uuid import UUID

import uuid_utils


def new_uuid7() -> UUID:
    """Return a time-ordered UUID v7 as a stdlib UUID."""
    return UUID(bytes=uuid_utils.uuid7().bytes)


def zero_uuid() -> UUID:
    return UUID(int=0)
