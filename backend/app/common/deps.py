"""Shared FastAPI dependencies backed by app.state."""

from __future__ import annotations

from typing import cast

from fastapi import Request
from redis.asyncio import Redis

from app.common.errors import ServiceUnavailable
from app.common.task_stream import TaskStreamStore
from app.core.clock import Clock
from app.core.config import Settings
from app.data_layer.storage.base import ObjectStorage


def get_settings_dep(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_redis(request: Request) -> Redis:
    redis = getattr(request.app.state, "redis", None)
    if redis is None:
        raise ServiceUnavailable("Redis is not configured")
    return cast(Redis, redis)


def get_task_stream(request: Request) -> TaskStreamStore:
    store = getattr(request.app.state, "task_stream", None)
    if store is None:
        raise ServiceUnavailable("Task stream storage is not configured")
    return cast(TaskStreamStore, store)


def get_storage(request: Request) -> ObjectStorage:
    storage = getattr(request.app.state, "storage", None)
    if storage is None:
        raise ServiceUnavailable("Storage is not configured")
    return cast(ObjectStorage, storage)


def get_clock(request: Request) -> Clock:
    return cast(Clock, request.app.state.clock)
