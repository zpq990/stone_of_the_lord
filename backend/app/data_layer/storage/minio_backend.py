"""MinIO object storage backend (sync client wrapped in a thread pool)."""

from __future__ import annotations

import io
from pathlib import Path
from typing import BinaryIO

import anyio
from minio import Minio
from minio.error import S3Error

from app.core.config import Settings


class MinioStorage:
    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.minio_bucket
        self.client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )

    async def ensure_bucket(self) -> None:
        def _ensure() -> None:
            if not self.client.bucket_exists(self.bucket):
                self.client.make_bucket(self.bucket)

        await anyio.to_thread.run_sync(_ensure)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        def _put() -> None:
            self.client.put_object(
                self.bucket,
                key,
                io.BytesIO(data),
                length=len(data),
                content_type=content_type,
            )

        await anyio.to_thread.run_sync(_put)

    async def put_stream(self, key: str, fileobj: BinaryIO, content_type: str, length: int) -> None:
        def _put() -> None:
            self.client.put_object(
                self.bucket,
                key,
                fileobj,
                length=length,
                content_type=content_type,
            )

        await anyio.to_thread.run_sync(_put)

    async def get(self, key: str) -> bytes:
        def _get() -> bytes:
            response = self.client.get_object(self.bucket, key)
            try:
                return response.read()
            finally:
                response.close()
                response.release_conn()

        return await anyio.to_thread.run_sync(_get)

    async def get_to_file(self, key: str, destination: Path) -> None:
        def _copy() -> None:
            destination.parent.mkdir(parents=True, exist_ok=True)
            self.client.fget_object(self.bucket, key, str(destination))

        await anyio.to_thread.run_sync(_copy)

    async def delete(self, key: str) -> None:
        await anyio.to_thread.run_sync(lambda: self.client.remove_object(self.bucket, key))

    async def exists(self, key: str) -> bool:
        def _exists() -> bool:
            try:
                self.client.stat_object(self.bucket, key)
                return True
            except S3Error as exc:
                if exc.code in {"NoSuchKey", "NoSuchObject", "NoSuchBucket"}:
                    return False
                raise

        return await anyio.to_thread.run_sync(_exists)

    async def health(self) -> bool:
        try:
            return await anyio.to_thread.run_sync(lambda: self.client.bucket_exists(self.bucket))
        except Exception:
            return False
