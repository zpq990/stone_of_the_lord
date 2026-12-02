"""SSE frame parser for the CLI."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SSEFrame:
    event: str
    data: dict[str, Any]


def iter_sse(lines: Iterable[str]) -> Iterator[SSEFrame]:
    event = "message"
    data_lines: list[str] = []
    for line in lines:
        if line == "":
            frame = _flush(event, data_lines)
            if frame is not None:
                yield frame
            event = "message"
            data_lines = []
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:") :].lstrip())
    frame = _flush(event, data_lines)
    if frame is not None:
        yield frame


def _flush(event: str, data_lines: list[str]) -> SSEFrame | None:
    if not data_lines:
        return None
    raw = "\n".join(data_lines)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {"raw": raw}
    if not isinstance(data, dict):
        data = {"value": data}
    return SSEFrame(event=event, data=data)
