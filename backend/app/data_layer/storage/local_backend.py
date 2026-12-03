"""Filesystem-backed object storage (dev/test fallback for MinIO)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import BinaryIO

import anyio


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        candidate = (self.root / key).resolve()
        if not str(candidate).startswith(str(self.root.resolve())):
            raise ValueError("invalid storage key")
        return candidate

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        await anyio.to_thread.run_sync(_write)

    async def put_stream(self, key: str, fileobj: BinaryIO, content_type: str, length: int) -> None:
        path = self._path(key)

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as handle:
                shutil.copyfileobj(fileobj, handle, length=1024 * 1024)

        await anyio.to_thread.run_sync(_write)

    async def get(self, key: str) -> bytes:
        path = self._path(key)
        return await anyio.to_thread.run_sync(path.read_bytes)

    async def get_to_file(self, key: str, destination: Path) -> None:
        path = self._path(key)

        def _copy() -> None:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)

        await anyio.to_thread.run_sync(_copy)

    async def delete(self, key: str) -> None:
        path = self._path(key)

        def _delete() -> None:
            if path.exists():
                path.unlink()

        await anyio.to_thread.run_sync(_delete)

    async def exists(self, key: str) -> bool:
        path = self._path(key)
        return await anyio.to_thread.run_sync(path.exists)

    async def health(self) -> bool:
        try:
            return await anyio.to_thread.run_sync(lambda: self.root.is_dir())
        except OSError:
            return False
