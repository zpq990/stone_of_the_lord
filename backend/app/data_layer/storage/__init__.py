"""Storage backend factory."""

from __future__ import annotations

from app.core.config import Settings
from app.data_layer.storage.base import ObjectStorage
from app.data_layer.storage.local_backend import LocalStorage
from app.data_layer.storage.minio_backend import MinioStorage


def build_storage(settings: Settings) -> ObjectStorage:
    if settings.storage_backend == "local":
        return LocalStorage(settings.local_storage_dir)
    return MinioStorage(settings)
