"""File upload/download routes backed by the object storage abstraction."""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile

from app.auth.deps import require_any_scope
from app.common.deps import get_clock, get_settings_dep, get_storage
from app.common.errors import PayloadTooLarge, ValidationError, get_trace_id
from app.common.ids import new_uuid7
from app.common.media import content_matches_mime, extension_for, material_type_for
from app.common.pagination import PageParams, page_params
from app.common.principal import Principal
from app.common.schemas import CamelModel
from app.core.clock import Clock
from app.core.config import Settings
from app.data_layer.deps import get_data_layer
from app.data_layer.registry import FilterSet
from app.data_layer.service import DataLayerService
from app.data_layer.storage.base import ObjectStorage

router = APIRouter(prefix="/api/v1/files", tags=["files"])

FILE_SCOPES: tuple[str, ...] = ("sales:rw", "research:rw", "copywriting:rw", "video:rw")
UPLOAD_CHUNK_BYTES = 1024 * 1024

MaterialType = Literal["image", "audio", "video", "text", "document"]


class FileMeta(CamelModel):
    id: UUID
    type: str
    filename: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    checksum: str | None = None
    source: str = "user_upload"
    download_url: str
    created_at: datetime


class FileMetaPage(CamelModel):
    items: list[FileMeta]
    next_cursor: str | None = None
    has_more: bool


def _to_meta(record: dict[str, Any]) -> FileMeta:
    return FileMeta.model_validate({**record, "download_url": f"/api/v1/files/{record['id']}"})


@router.get("", response_model=FileMetaPage)
async def list_files(
    principal: Annotated[Principal, Depends(require_any_scope(*FILE_SCOPES))],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
    page: Annotated[PageParams, Depends(page_params)],
    file_type: Annotated[MaterialType | None, Query(alias="type")] = None,
) -> FileMetaPage:
    filters = FilterSet(equals={"type": file_type}) if file_type else None
    result = await service.list(
        "material",
        principal.tenant_id,
        principal.user_id,
        page,
        filters,
    )
    return FileMetaPage(
        items=[_to_meta(item) for item in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


@router.post("", response_model=FileMeta, status_code=201)
async def upload_file(
    request: Request,
    file: Annotated[UploadFile, File(...)],
    principal: Annotated[Principal, Depends(require_any_scope(*FILE_SCOPES))],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
    storage: Annotated[ObjectStorage, Depends(get_storage)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> FileMeta:
    mime = (file.content_type or "application/octet-stream").lower()
    material_type = material_type_for(mime)
    if material_type is None:
        raise ValidationError("Unsupported file type", details={"mimeType": mime})

    limit = settings.upload_limit_for(material_type)
    if file.size is not None and file.size > limit:
        raise PayloadTooLarge(
            "Uploaded file is too large",
            details={"maxBytes": limit, "actualBytes": file.size},
        )

    digest = hashlib.sha256()
    size = 0
    head = b""
    while chunk := await file.read(UPLOAD_CHUNK_BYTES):
        if not head:
            head = chunk[:1024]
            if not content_matches_mime(mime, head):
                raise ValidationError(
                    "File content does not match its declared type",
                    details={"reason": "file_content_mismatch", "mimeType": mime},
                )
        size += len(chunk)
        if size > limit:
            raise PayloadTooLarge(
                "Uploaded file is too large",
                details={"maxBytes": limit, "actualBytes": size},
            )
        digest.update(chunk)
    if size == 0:
        raise ValidationError(
            "Uploaded file is empty",
            details={"reason": "empty_file"},
        )
    await file.seek(0)

    quota = settings.upload_user_quota_bytes
    if quota > 0:
        used = await service.material_bytes_used(
            principal.tenant_id,
            principal.user_id,
            source="user_upload",
        )
        if used + size > quota:
            raise PayloadTooLarge(
                "Upload storage quota exceeded",
                details={
                    "reason": "storage_quota_exceeded",
                    "usedBytes": used,
                    "limitBytes": quota,
                    "requestedBytes": size,
                },
            )

    filename = Path(file.filename or "file").name
    extension = extension_for(filename, mime)
    now = clock.now()
    key = f"{principal.tenant_id}/{principal.user_id}/{now:%Y/%m}/{new_uuid7().hex}{extension}"

    await storage.put_stream(key, file.file, mime, size)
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
                "size_bytes": size,
                "checksum": digest.hexdigest(),
                "source": "user_upload",
                "meta": {},
            },
            trace_id=get_trace_id(request),
        )
    except Exception:
        await storage.delete(key)
        raise
    return _to_meta(result)


@router.get("/{material_id}/meta", response_model=FileMeta)
async def get_file_meta(
    material_id: UUID,
    principal: Annotated[Principal, Depends(require_any_scope(*FILE_SCOPES))],
    service: Annotated[DataLayerService, Depends(get_data_layer)],
) -> FileMeta:
    result = await service.get("material", material_id, principal.tenant_id, principal.user_id)
    return _to_meta(result)


@router.get("/{material_id}")
async def download_file(
    material_id: UUID,
    principal: Annotated[Principal, Depends(require_any_scope(*FILE_SCOPES))],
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
