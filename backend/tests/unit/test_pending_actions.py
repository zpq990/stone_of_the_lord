"""Unit tests for pending-action store degradation."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.agents.sales.actions.pending import PendingActionStore
from app.common import metrics
from app.common.errors import ServiceUnavailable


class _BrokenRedis:
    async def set(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def getdel(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")

    async def delete(self, *args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unavailable")


def _degraded(op: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "stone_redis_degraded_total", {"component": "sales_action", "op": op}
        )
        or 0.0
    )


async def test_create_maps_redis_io_error_to_503() -> None:
    before = _degraded("create")
    store = PendingActionStore(_BrokenRedis(), 600)  # type: ignore[arg-type]
    with pytest.raises(ServiceUnavailable) as info:
        await store.create(uuid4(), {"action": "create_card"})
    assert info.value.code == "action_store_unavailable"
    assert info.value.details == {"retryable": True}
    assert info.value.headers["Retry-After"] == "1"
    assert _degraded("create") == before + 1


async def test_consume_maps_redis_io_error_to_503() -> None:
    before = _degraded("consume")
    store = PendingActionStore(_BrokenRedis(), 600)  # type: ignore[arg-type]
    with pytest.raises(ServiceUnavailable) as info:
        await store.consume(uuid4(), uuid4())
    assert info.value.code == "action_store_unavailable"
    assert _degraded("consume") == before + 1


async def test_delete_maps_redis_io_error_to_503() -> None:
    before = _degraded("delete")
    store = PendingActionStore(_BrokenRedis(), 600)  # type: ignore[arg-type]
    with pytest.raises(ServiceUnavailable) as info:
        await store.delete(uuid4(), uuid4())
    assert info.value.code == "action_store_unavailable"
    assert _degraded("delete") == before + 1
