"""Object storage abstraction."""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO, Protocol


class ObjectStorage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...

    async def put_stream(
        self, key: str, fileobj: BinaryIO, content_type: str, length: int
    ) -> None: ...

    async def get(self, key: str) -> bytes: ...

    async def get_to_file(self, key: str, destination: Path) -> None: ...

    async def delete(self, key: str) -> None: ...

    async def exists(self, key: str) -> bool: ...

    async def health(self) -> bool: ...
