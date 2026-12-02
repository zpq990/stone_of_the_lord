"""File upload/download routes backed by the object storage abstraction."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile

from app.auth.deps import require_any_scope
from app.common.deps import get_clock, get_settings_dep, get_storage
from app.common.errors import PayloadTooLarge, ValidationError, get_trace_id
from app.common.ids import new_uuid7
from app.common.principal import Principal
from app.common.schemas import CamelModel
from app.core.clock import Clock
from app.core.config import Settings
from app.data_layer.deps import get_data_layer
from app.data_layer.service import DataLayerService
from app.data_layer.storage.base import ObjectStorage

router = APIRouter(prefix="/api/v1/files", tags=["files"])

MIME_TO_TYPE: dict[str, str] = {
    "image/png": "image",
    "image/jpeg": "image",
    "image/webp": "image",
    "image/gif": "image",
    "audio/mpeg": "audio",
    "audio/wav": "audio",
    "audio/x-wav": "audio",
    "audio/mp4": "audio",
    "video/mp4": "video",
    "video/quicktime": "video",
    "video/webm": "video",
    "text/plain": "text",
    "text/markdown": "text",
    "application/json": "text",
    "application/pdf": "document",
    "application/msword": "document",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "document",
    "application/vnd.ms-excel": "document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "document",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "document",
}

MIME_TO_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".m4a",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "application/json": ".json",
    "application/pdf": ".pdf",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
}

_SAFE_EXT = re.compile(r"^\.[a-z0-9]{1,8}$")


class FileMeta(CamelModel):
    id: UUID
    type: str
    filename: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    checksum: str | None = None
    created_at: datetime


def _extension(filename: str | None, mime: str) -> str:
    suffix = Path(filename or "").suffix.lower()
    if _SAFE_EXT.match(suffix):
        return suffix
    return MIME_TO_EXT.get(mime, "")


@router.post("", response_model=FileMeta, status_code=201)
async def upload_file(
    request: Request,
    file: Annotated[UploadFile, File(...)],
    principal: Annotated[
        Principal, Depends(require_any_scope("sales:rw", "research:rw", "copywriting:rw"))
    ],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
    storage: Annotated[ObjectStorage, Depends(get_storage)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> FileMeta:
    data = await file.read()
    if len(data) > settings.upload_max_bytes:
        raise PayloadTooLarge(
            "Uploaded file is too large",
            details={"maxBytes": settings.upload_max_bytes, "actualBytes": len(data)},
        )

    mime = (file.content_type or "application/octet-stream").lower()
    material_type = MIME_TO_TYPE.get(mime)
    if material_type is None:
        raise ValidationError("Unsupported file type", details={"mimeType": mime})

    filename = Path(file.filename or "file").name
    extension = _extension(filename, mime)
    now = clock.now()
    key = f"{principal.tenant_id}/{principal.user_id}/{now:%Y/%m}/{new_uuid7().hex}{extension}"
    checksum = hashlib.sha256(data).hexdigest()

    await storage.put(key, data, mime)
    try:
        result = await service.create(
            "material",
            principal.tenant_id,
            principal.user_id,
            {
                "type": material_type,
                "storage_key": key,
                "filename": filename,
                "mime_type": mime,
                "size_bytes": len(data),
                "checksum": checksum,
                "source": "user_upload",
                "meta": {},
            },
            trace_id=get_trace_id(request),
        )
    except Exception:
        await storage.delete(key)
        raise
    return FileMeta.model_validate(result)


@router.get("/{material_id}/meta", response_model=FileMeta)
async def get_file_meta(
    material_id: UUID,
    principal: Annotated[
        Principal, Depends(require_any_scope("sales:rw", "research:rw", "copywriting:rw"))
    ],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
) -> FileMeta:
    result = await service.get("material", material_id, principal.tenant_id, principal.user_id)
    return FileMeta.model_validate(result)


@router.get("/{material_id}")
async def download_file(
    material_id: UUID,
    principal: Annotated[
        Principal, Depends(require_any_scope("sales:rw", "research:rw", "copywriting:rw"))
    ],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
    storage: Annotated[ObjectStorage, Depends(get_storage)],
) -> Response:
    result = await service.get("material", material_id, principal.tenant_id, principal.user_id)
    data = await storage.get(result["storage_key"])
    filename = result.get("filename") or "file"
    return Response(
        content=data,
        media_type=result.get("mime_type") or "application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
