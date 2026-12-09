"""Unit tests for upload MIME signature checks."""

from __future__ import annotations

import pytest

from app.common.media import content_matches_mime

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 32
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"0" * 32
GIF = b"GIF89a" + b"0" * 32
MP3_ID3 = b"ID3\x04\x00\x00" + b"0" * 32
MP3_FRAME = b"\xff\xfb\x90\x64" + b"0" * 32
WAV = b"RIFF" + b"\x00\x00\x00\x00" + b"WAVE" + b"0" * 32
MP4 = b"\x00\x00\x00\x18ftypisom" + b"0" * 32
WEBM = b"\x1aE\xdf\xa3" + b"0" * 32
PDF = b"%PDF-1.7\n" + b"0" * 32
ZIP = b"PK\x03\x04" + b"0" * 32
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 32


@pytest.mark.parametrize(
    ("mime", "head"),
    [
        ("image/png", PNG),
        ("image/jpeg", JPEG),
        ("image/webp", WEBP),
        ("image/gif", GIF),
        ("audio/mpeg", MP3_ID3),
        ("audio/mpeg", MP3_FRAME),
        ("audio/wav", WAV),
        ("audio/x-wav", WAV),
        ("audio/mp4", MP4),
        ("video/mp4", MP4),
        ("video/quicktime", MP4),
        ("video/webm", WEBM),
        ("application/pdf", PDF),
        (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ZIP,
        ),
        ("application/msword", OLE),
        ("text/plain", b"hello\xe4\xb8\x96\xe7\x95\x8c"),
    ],
)
def test_content_matches_declared_mime(mime: str, head: bytes) -> None:
    assert content_matches_mime(mime, head)


@pytest.mark.parametrize(
    ("mime", "head"),
    [
        ("image/png", b"not a png"),
        ("image/jpeg", PNG),
        ("application/pdf", b"PK\x03\x04"),
        ("text/plain", b"hello\x00world"),
        ("video/mp4", b"RIFF0000WAVE"),
        ("audio/mpeg", b"\x00\x00\x00"),
    ],
)
def test_content_rejects_mismatched_mime(mime: str, head: bytes) -> None:
    assert not content_matches_mime(mime, head)


def test_unknown_mime_is_left_to_material_type_check() -> None:
    assert content_matches_mime("application/octet-stream", b"\x00\x01")
