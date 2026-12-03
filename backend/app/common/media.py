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

_SAFE_EXT = re.compile(r"^\.[a-z0-9]{1,8}$")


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
