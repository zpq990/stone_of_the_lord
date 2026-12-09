"""Video agent internal types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

BoundaryKind = Literal["word", "sentence"]


@dataclass(frozen=True)
class SpeechBoundary:
    """A spoken segment reported by the TTS engine, in seconds."""

    start: float
    end: float
    text: str
    kind: BoundaryKind = "sentence"


@dataclass(frozen=True)
class ResolvedMaterial:
    id: UUID
    type: str
    storage_key: str
    mime_type: str | None
    filename: str | None
    size_bytes: int | None


@dataclass(frozen=True)
class ResolvedInputs:
    images: tuple[ResolvedMaterial, ...]
    audio: ResolvedMaterial | None = None
