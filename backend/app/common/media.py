"""Media type and upload helpers shared by file and video routes."""

from __future__ import annotations

import re
from pathlib import Path

MIME_TO_TYPE: dict[str, str] = {
    "image/png": "image",
    "image/jpeg": "image",
    "image/webp": "image",
    "image/gif": "image",
    "audio/mpeg": "audio",
    "audio/wav": "audio",
    "audio/x-wav": "audio",
    "audio/wave": "audio",
    "audio/mp4": "audio",
    "audio/x-m4a": "audio",
    "audio/ogg": "audio",
    "audio/flac": "audio",
    "audio/aac": "audio",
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
    "audio/wave": ".wav",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/ogg": ".ogg",
    "audio/flac": ".flac",
    "audio/aac": ".aac",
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

VIDEO_IMAGE_MIMES: frozenset[str] = frozenset({"image/png", "image/jpeg", "image/webp"})
VIDEO_AUDIO_MIMES: frozenset[str] = frozenset(
    {
        "audio/mpeg",
        "audio/wav",
        "audio/x-wav",
        "audio/wave",
        "audio/mp4",
        "audio/x-m4a",
        "audio/ogg",
        "audio/flac",
        "audio/aac",
    }
)

_TEXT_MIMES: frozenset[str] = frozenset({"text/plain", "text/markdown", "application/json"})
_OLE_MIMES: frozenset[str] = frozenset(
    {
        "application/msword",
        "application/vnd.ms-excel",
    }
)
_OOXML_MIMES: frozenset[str] = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }
)
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"

_SAFE_EXT = re.compile(r"^\.[a-z0-9]{1,8}$")


def _riff_form(head: bytes, form: bytes) -> bool:
    return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == form


def _mp4_family(head: bytes) -> bool:
    return len(head) >= 12 and head[4:8] == b"ftyp"


def _quicktime(head: bytes) -> bool:
    return _mp4_family(head) or (
        len(head) >= 8 and head[4:8] in {b"moov", b"mdat", b"wide", b"free", b"skip"}
    )


def _mpeg_audio(head: bytes) -> bool:
    if head.startswith(b"ID3"):
        return True
    return len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0


def content_matches_mime(mime: str, head: bytes) -> bool:
    """Check common file signatures against the declared MIME type.

    ``head`` should contain at least the first 32 bytes (1 KiB for text).
    Unknown MIME types are already rejected by ``material_type_for``.
    """
    mime = mime.lower()
    if mime == "image/png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if mime == "image/jpeg":
        return head.startswith(b"\xff\xd8\xff")
    if mime == "image/webp":
        return _riff_form(head, b"WEBP")
    if mime == "image/gif":
        return head.startswith((b"GIF87a", b"GIF89a"))
    if mime == "audio/mpeg":
        return _mpeg_audio(head)
    if mime in {"audio/wav", "audio/x-wav", "audio/wave"}:
        return _riff_form(head, b"WAVE")
    if mime in {"audio/mp4", "audio/x-m4a"}:
        return _mp4_family(head)
    if mime == "audio/ogg":
        return head.startswith(b"OggS")
    if mime == "audio/flac":
        return head.startswith(b"fLaC")
    if mime == "audio/aac":
        return _mpeg_audio(head)
    if mime == "video/mp4":
        return _mp4_family(head)
    if mime == "video/quicktime":
        return _quicktime(head)
    if mime == "video/webm":
        return head.startswith(b"\x1aE\xdf\xa3")
    if mime == "application/pdf":
        return head.startswith(b"%PDF-")
    if mime in _OLE_MIMES:
        return head.startswith(_OLE_MAGIC)
    if mime in _OOXML_MIMES:
        return head.startswith(_ZIP_MAGIC)
    if mime in _TEXT_MIMES:
        return b"\x00" not in head
    return True


def material_type_for(mime: str) -> str | None:
    return MIME_TO_TYPE.get(mime.lower())


def extension_for(filename: str | None, mime: str) -> str:
    mime = mime.lower()
    expected = MIME_TO_EXT.get(mime, "")
    suffix = Path(filename or "").suffix.lower()
    if expected and _SAFE_EXT.match(suffix) and suffix == expected:
        return suffix
    return expected


def is_video_image_mime(mime: str | None) -> bool:
    return (mime or "").lower() in VIDEO_IMAGE_MIMES


def is_video_audio_mime(mime: str | None) -> bool:
    return (mime or "").lower() in VIDEO_AUDIO_MIMES
