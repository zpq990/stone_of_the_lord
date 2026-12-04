"""Build and write ASS subtitles from a generated video script."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

_SENTENCE_SPLIT = re.compile(r"[。！？!?；;]+|\n+")
_CHUNK_SPLIT = re.compile(r"[，,、：:]+")
_MARKDOWN_LINE = re.compile(r"^\s{0,3}(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+)", re.MULTILINE)
_CODE_FENCE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE = re.compile(r"`([^`]*)`")


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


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


def split_script(script: str, *, max_chars: int = 24) -> list[str]:
    """Split a script into readable caption chunks."""
    if max_chars < 4:
        raise ValueError("max_chars must be at least 4")
    cleaned = clean_script(script)
    if not cleaned:
        return []
    chunks: list[str] = []
    for sentence in _SENTENCE_SPLIT.split(cleaned):
        sentence = sentence.strip(" ，,、：:；;。！？!?")
        if len(sentence) < 2:
            continue
        chunks.extend(_split_long(sentence, max_chars))
    return [chunk for chunk in chunks if chunk]


def build_cues(script: str, duration: float, *, max_chars: int = 24) -> list[Cue]:
    """Distribute caption chunks across the video duration by character count."""
    if not math.isfinite(duration) or duration <= 0:
        return []
    texts = split_script(script, max_chars=max_chars)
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
