"""Text-to-speech providers for generated video voiceovers."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import re
import wave
from pathlib import Path
from typing import Any, Protocol

from app.agents.video.types import SpeechBoundary
from app.core.config import Settings

logger = logging.getLogger(__name__)

_TICKS_PER_SECOND = 10_000_000
_MOCK_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;\n])")


class TTSError(Exception):
    """TTS failure with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class TTSProvider(Protocol):
    @property
    def available(self) -> bool: ...

    @property
    def output_suffix(self) -> str: ...

    async def synthesize(self, text: str, path: Path) -> list[SpeechBoundary]: ...


def _load_edge_tts() -> Any:
    import edge_tts

    return edge_tts


def _file_size(path: Path) -> int:
    return path.stat().st_size if path.is_file() else 0


def _parse_boundary_metadata(path: Path) -> list[SpeechBoundary]:
    """Parse edge-tts JSONL metadata; malformed/missing metadata means no timing."""
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        logger.warning("unable to read edge tts metadata", exc_info=True)
        return []
    boundaries: list[SpeechBoundary] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
            boundary_type = payload.get("type")
            if boundary_type not in ("WordBoundary", "SentenceBoundary"):
                continue
            start = float(payload["offset"]) / _TICKS_PER_SECOND
            duration = float(payload["duration"]) / _TICKS_PER_SECOND
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
        text = str(payload.get("text") or "").strip()
        if not text or start < 0 or duration <= 0:
            continue
        boundaries.append(
            SpeechBoundary(
                start=round(start, 4),
                end=round(start + duration, 4),
                text=text,
                kind="word" if boundary_type == "WordBoundary" else "sentence",
            )
        )
    return boundaries


class EdgeTTSProvider:
    """Microsoft Edge online TTS (edge-tts)."""

    def __init__(self, *, voice: str, rate: str, timeout_seconds: float) -> None:
        self.voice = voice
        self.rate = rate
        self.timeout_seconds = timeout_seconds

    @property
    def available(self) -> bool:
        return importlib.util.find_spec("edge_tts") is not None

    @property
    def output_suffix(self) -> str:
        return ".mp3"

    async def synthesize(self, text: str, path: Path) -> list[SpeechBoundary]:
        try:
            edge_tts = _load_edge_tts()
        except ImportError as exc:
            raise TTSError("video_tts_failed", "TTS 依赖未安装") from exc
        metadata_path = path.with_name(f"{path.name}.jsonl")
        try:
            communicate = edge_tts.Communicate(
                text,
                self.voice,
                rate=self.rate,
                boundary="WordBoundary",
            )
            await asyncio.wait_for(
                communicate.save(str(path), str(metadata_path)),
                timeout=self.timeout_seconds,
            )
        except TimeoutError as exc:
            raise TTSError("video_tts_failed", "语音合成超时，请稍后重试") from exc
        except Exception as exc:
            logger.warning("edge tts synthesis failed", exc_info=True)
            raise TTSError("video_tts_failed", "语音合成失败，请稍后重试") from exc
        size = await asyncio.to_thread(_file_size, path)
        if size == 0:
            raise TTSError("video_tts_failed", "语音合成未返回音频")
        return await asyncio.to_thread(_parse_boundary_metadata, metadata_path)


class MockTTSProvider:
    """Deterministic silent WAV for tests and offline local demos."""

    def __init__(self) -> None:
        self.last_text: str | None = None

    @property
    def available(self) -> bool:
        return True

    @property
    def output_suffix(self) -> str:
        return ".wav"

    async def synthesize(self, text: str, path: Path) -> list[SpeechBoundary]:
        self.last_text = text
        duration = max(1.0, min(60.0, len(text) * 0.18))
        sample_rate = 24_000
        frames = int(duration * sample_rate)
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(sample_rate)
            handle.writeframes(b"\x00\x00" * frames)
        return _mock_boundaries(text, duration)


def _mock_boundaries(text: str, duration: float) -> list[SpeechBoundary]:
    sentences = [part.strip() for part in _MOCK_SENTENCE_SPLIT.split(text) if part.strip()]
    if not sentences:
        return []
    weights = [max(1, len(sentence)) for sentence in sentences]
    total_weight = sum(weights)
    boundaries: list[SpeechBoundary] = []
    cursor = 0.0
    for index, (sentence, weight) in enumerate(zip(sentences, weights, strict=True)):
        end = duration if index == len(sentences) - 1 else cursor + duration * weight / total_weight
        boundaries.append(SpeechBoundary(start=round(cursor, 3), end=round(end, 3), text=sentence))
        cursor = end
    return boundaries


def build_tts_provider(settings: Settings) -> TTSProvider | None:
    if settings.video_tts_provider == "none":
        return None
    if settings.video_tts_provider == "mock":
        return MockTTSProvider()
    return EdgeTTSProvider(
        voice=settings.video_tts_voice,
        rate=settings.video_tts_rate,
        timeout_seconds=settings.video_tts_timeout_seconds,
    )
