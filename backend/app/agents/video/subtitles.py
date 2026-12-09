"""Build and write ASS subtitles from a generated video script."""

from __future__ import annotations

import math
import re
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.agents.video.types import BoundaryKind, SpeechBoundary

_SENTENCE_SPLIT = re.compile(r"[。！？!?；;]+|\n+")
_CHUNK_SPLIT = re.compile(r"[，,、：:]+")
_MARKDOWN_LINE = re.compile(r"^\s{0,3}(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+)", re.MULTILINE)
_CODE_FENCE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_NON_WORD = re.compile(r"[\s\W_]+")

TimingSource = Literal["tts", "estimated", "none"]


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class SentenceTiming:
    index: int
    text: str
    start: float
    end: float
    cue_start: int
    cue_end: int


@dataclass(frozen=True)
class WordTiming:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Timing:
    source: TimingSource
    cues: tuple[Cue, ...]
    sentences: tuple[SentenceTiming, ...]
    words: tuple[WordTiming, ...] = ()


def clean_script(script: str) -> str:
    """Remove Markdown/code noise while keeping readable punctuation."""
    text = _CODE_FENCE.sub(" ", script)
    text = _INLINE_CODE.sub(r"\1", text)
    text = _MARKDOWN_LINE.sub("", text)
    text = text.replace("**", "").replace("__", "")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _split_long(text: str, max_chars: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for part in _CHUNK_SPLIT.split(text):
        part = part.strip()
        if not part:
            continue
        while len(part) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(part[:max_chars])
            part = part[max_chars:]
        if not part:
            continue
        candidate = f"{current}，{part}" if current else part
        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current)
            current = part
    if current:
        chunks.append(current)
    return chunks


def split_sentences(script: str) -> list[str]:
    """Split a script into trimmed sentences without chunking long ones."""
    cleaned = clean_script(script)
    if not cleaned:
        return []
    sentences: list[str] = []
    for sentence in _SENTENCE_SPLIT.split(cleaned):
        sentence = sentence.strip(" ，,、：:；;。！？!?")
        if len(sentence) < 2:
            continue
        sentences.append(sentence)
    return sentences


def split_script(script: str, *, max_chars: int = 24) -> list[str]:
    """Split a script into readable caption chunks."""
    if max_chars < 4:
        raise ValueError("max_chars must be at least 4")
    chunks: list[str] = []
    for sentence in split_sentences(script):
        chunks.extend(_split_long(sentence, max_chars))
    return [chunk for chunk in chunks if chunk]


def build_cues(script: str, duration: float, *, max_chars: int = 24) -> list[Cue]:
    """Distribute caption chunks across the video duration by character count."""
    return list(build_timing(script, duration, max_chars=max_chars).cues)


def build_timing(
    script: str,
    duration: float,
    boundaries: Sequence[SpeechBoundary] | None = None,
    *,
    max_chars: int = 24,
) -> Timing:
    """Build caption timing, anchored to TTS boundaries when they line up."""
    if max_chars < 4:
        raise ValueError("max_chars must be at least 4")
    if not math.isfinite(duration) or duration <= 0:
        return Timing("none", (), ())

    sentences = split_sentences(script)
    if not sentences:
        return Timing("none", (), ())

    chunks_by_sentence = [_split_long(sentence, max_chars) for sentence in sentences]
    estimated_cues = _estimated_cues(chunks_by_sentence, duration)
    estimated_sentences = _sentence_timings(sentences, chunks_by_sentence, estimated_cues)

    if boundaries:
        parsed = _boundary_windows(boundaries, duration)
        if parsed is not None:
            windows = _align_segments_to_boundaries(sentences, parsed, duration)
            if windows is not None:
                all_chunks = [chunk for chunks in chunks_by_sentence for chunk in chunks]
                chunk_windows = _align_segments_to_boundaries(all_chunks, parsed, duration)
                tts_result = _tts_cues(
                    sentences,
                    chunks_by_sentence,
                    windows,
                    duration,
                    chunk_windows=chunk_windows,
                )
                if tts_result is not None:
                    cues, sentence_timings = tts_result
                    words: tuple[WordTiming, ...] = ()
                    if all(window.kind == "word" for window in parsed):
                        words = tuple(
                            WordTiming(
                                start=round(window.start, 3),
                                end=round(window.end, 3),
                                text=window.text,
                            )
                            for window in parsed
                        )
                    return Timing("tts", tuple(cues), tuple(sentence_timings), words)

    return Timing("estimated", tuple(estimated_cues), tuple(estimated_sentences))


def _estimated_cues(chunks_by_sentence: Sequence[list[str]], duration: float) -> list[Cue]:
    texts = [chunk for chunks in chunks_by_sentence for chunk in chunks]
    if not texts:
        return []
    weights = [max(1, len(text)) for text in texts]
    total_weight = sum(weights)
    cues: list[Cue] = []
    cursor = 0.0
    for index, (text, weight) in enumerate(zip(texts, weights, strict=True)):
        start = cursor
        if index == len(texts) - 1:
            end = duration
        else:
            end = min(duration, start + duration * weight / total_weight)
            if end <= start:
                end = min(duration, start + 0.01)
        cues.append(Cue(start=round(start, 3), end=round(end, 3), text=text))
        cursor = end
    return cues


def _sentence_timings(
    sentences: Sequence[str],
    chunks_by_sentence: Sequence[list[str]],
    cues: Sequence[Cue],
) -> list[SentenceTiming]:
    timings: list[SentenceTiming] = []
    cue_index = 0
    for index, (sentence, chunks) in enumerate(zip(sentences, chunks_by_sentence, strict=True)):
        count = len(chunks)
        if count == 0 or cue_index >= len(cues):
            timings.append(SentenceTiming(index, sentence, 0.0, 0.0, cue_index, cue_index))
            continue
        timings.append(
            SentenceTiming(
                index=index,
                text=sentence,
                start=cues[cue_index].start,
                end=cues[cue_index + count - 1].end,
                cue_start=cue_index,
                cue_end=cue_index + count,
            )
        )
        cue_index += count
    return timings


def _normalize_for_match(text: str) -> str:
    return _NON_WORD.sub("", text)


@dataclass(frozen=True)
class _BoundaryWindow:
    text: str
    normalized: str
    start: float
    end: float
    kind: BoundaryKind


def _boundary_windows(
    boundaries: Sequence[SpeechBoundary], duration: float
) -> list[_BoundaryWindow] | None:
    """Normalize usable boundaries and clamp them to the audio duration."""
    windows: list[_BoundaryWindow] = []
    previous_start = -1.0
    for boundary in boundaries:
        normalized = _normalize_for_match(boundary.text)
        if not normalized:
            continue
        start = min(max(0.0, boundary.start), duration)
        end = min(max(0.0, boundary.end), duration)
        if end - start <= 0:
            continue
        if start + 1e-6 < previous_start:
            return None
        previous_start = start
        windows.append(
            _BoundaryWindow(
                text=boundary.text,
                normalized=normalized,
                start=start,
                end=end,
                kind=boundary.kind,
            )
        )
    return windows or None


def _align_segments_to_boundaries(
    segments: Sequence[str],
    boundary_windows: Sequence[_BoundaryWindow],
    duration: float,
) -> list[tuple[float, float]] | None:
    """Map normalized character positions to speech time; None means no alignment."""
    normalized_segments = [_normalize_for_match(segment) for segment in segments]
    if not all(normalized_segments):
        return None
    if "".join(window.normalized for window in boundary_windows) != "".join(normalized_segments):
        return None

    windows = [(window.start, window.end) for window in boundary_windows]
    offsets = [0]
    for window in boundary_windows:
        offsets.append(offsets[-1] + len(window.normalized))
    total_chars = offsets[-1]
    if total_chars <= 0:
        return None

    def interpolate(position: int, boundary_index: int) -> float:
        start, end = windows[boundary_index]
        char_start = offsets[boundary_index]
        char_end = offsets[boundary_index + 1]
        if char_end <= char_start:
            return start
        ratio = (position - char_start) / (char_end - char_start)
        return start + (end - start) * ratio

    def time_at_start(position: int) -> float:
        if position <= 0:
            return windows[0][0]
        if position >= total_chars:
            return windows[-1][1]
        index = bisect_left(offsets, position)
        if index < len(windows) and offsets[index] == position:
            return windows[index][0]
        return interpolate(position, index - 1)

    def time_at_end(position: int) -> float:
        if position <= 0:
            return windows[0][0]
        if position >= total_chars:
            return windows[-1][1]
        index = bisect_left(offsets, position)
        if index <= len(windows) and offsets[index] == position:
            return windows[index - 1][1]
        return interpolate(position, index - 1)

    segment_windows: list[tuple[float, float]] = []
    cursor = 0
    for normalized in normalized_segments:
        start_position = cursor
        end_position = cursor + len(normalized)
        cursor = end_position
        segment_windows.append((time_at_start(start_position), time_at_end(end_position)))

    adjusted: list[tuple[float, float]] = []
    previous_end = 0.0
    for start, end in segment_windows:
        start = max(start, previous_end)
        end = min(duration, end)
        if end - start < 0.01:
            return None
        adjusted.append((start, end))
        previous_end = end
    return adjusted


def _tts_cues(
    sentences: Sequence[str],
    chunks_by_sentence: Sequence[list[str]],
    windows: Sequence[tuple[float, float]],
    duration: float,
    *,
    chunk_windows: Sequence[tuple[float, float]] | None = None,
) -> tuple[list[Cue], list[SentenceTiming]] | None:
    cues: list[Cue] = []
    sentence_timings: list[SentenceTiming] = []
    previous_end = 0.0
    total_chunks = sum(len(chunks) for chunks in chunks_by_sentence)
    aligned = chunk_windows is not None and len(chunk_windows) == total_chunks
    chunk_index = 0
    for index, (sentence, chunks, window) in enumerate(
        zip(sentences, chunks_by_sentence, windows, strict=True)
    ):
        if not chunks:
            return None
        window_start, window_end = window
        weights = [max(1, len(chunk)) for chunk in chunks]
        total_weight = sum(weights)
        cursor = max(window_start, previous_end)
        cue_start = len(cues)
        for position, (chunk, weight) in enumerate(zip(chunks, weights, strict=True)):
            if aligned:
                assert chunk_windows is not None
                target_start, target_end = chunk_windows[chunk_index]
                start = min(max(target_start, cursor), duration)
                end = min(max(target_end, start + 0.001), duration)
            else:
                start = min(cursor, duration)
                if position == len(chunks) - 1:
                    end = window_end
                else:
                    end = min(
                        window_end,
                        start + (window_end - window_start) * weight / total_weight,
                    )
                end = min(max(end, start + 0.001), duration)
            cues.append(Cue(start=round(start, 3), end=round(end, 3), text=chunk))
            cursor = end
            chunk_index += 1
        sentence_timings.append(
            SentenceTiming(
                index=index,
                text=sentence,
                start=round(window_start, 3),
                end=round(window_end, 3),
                cue_start=cue_start,
                cue_end=len(cues),
            )
        )
        previous_end = cursor
    return cues, sentence_timings


def _ass_time(seconds: float) -> str:
    total_centiseconds = max(0, round(seconds * 100))
    hours, remainder = divmod(total_centiseconds, 360_000)
    minutes, remainder = divmod(remainder, 6_000)
    secs, centiseconds = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centiseconds:02d}"


def _ass_text(text: str) -> str:
    return (
        text.replace("\\", "＼")
        .replace("{", "（")
        .replace("}", "）")
        .replace("\r", "")
        .replace("\n", r"\N")
    )


def write_ass(
    cues: list[Cue],
    path: Path,
    *,
    width: int,
    height: int,
    font: str,
) -> None:
    """Write an ASS file with bottom-centered white captions and a dark outline."""
    font_size = max(16, round(height * 0.04))
    margin_v = max(12, round(height * 0.05))
    safe_font = font.replace(",", " ")
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{safe_font},{font_size},&H00FFFFFF,&H000000FF,"
        f"&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,2,0,2,20,20,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )
    lines = [
        f"Dialogue: 0,{_ass_time(cue.start)},{_ass_time(cue.end)},Default,,0,0,0,,"
        f"{_ass_text(cue.text)}"
        for cue in cues
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
