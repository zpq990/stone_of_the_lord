"""Unit tests for lease field helpers and instance identity."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.common.lease import lease_fields
from app.core.config import Settings


def test_lease_fields_sets_owner_expiry_and_heartbeat() -> None:
    now = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)

    fields = lease_fields(owner_id="worker-a", ttl_seconds=90, now=now)

    assert fields == {
        "owner_id": "worker-a",
        "lease_expires_at": now + timedelta(seconds=90),
        "heartbeat_at": now,
    }


def test_lease_fields_zero_ttl_expires_immediately() -> None:
    now = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)

    fields = lease_fields(owner_id="worker-a", ttl_seconds=0, now=now)

    assert fields["lease_expires_at"] == now


def test_default_instance_ids_are_unique_across_settings() -> None:
    first = Settings()
    second = Settings()

    assert first.instance_id.strip()
    assert second.instance_id.strip()
    assert first.instance_id != second.instance_id


def test_blank_instance_id_falls_back_to_default() -> None:
    settings = Settings(instance_id="   ")

    assert settings.instance_id.strip()
    assert settings.instance_id != "   "


def test_heartbeat_must_be_shorter_than_ttl() -> None:
    with pytest.raises(ValidationError):
        Settings(task_lease_ttl_seconds=10, task_lease_heartbeat_seconds=10)


def test_instance_guard_interval_must_be_shorter_than_ttl() -> None:
    with pytest.raises(ValidationError):
        Settings(instance_guard_ttl_seconds=20, instance_guard_interval_seconds=20)
