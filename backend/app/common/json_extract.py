"""Best-effort extraction of a JSON object from LLM text."""

from __future__ import annotations

import json
from typing import Any

_JSON_ERRORS = (TypeError, ValueError)


def extract_json_object(raw: str) -> dict[str, Any] | None:
    """Return the first parseable JSON object in ``raw``, or ``None``.

    LLMs sometimes wrap strict JSON in Markdown fences or prose.  Trying the
    whole string first keeps strict JSON fast; scanning backwards from the last
    closing brace handles fenced/prose output without accepting arrays or
    scalars.
    """

    candidates = [raw.strip()]
    end = raw.rfind("}")
    if end != -1:
        for start in range(end, -1, -1):
            if raw[start] == "{":
                candidates.append(raw[start : end + 1])

    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except _JSON_ERRORS:
            continue
        if isinstance(payload, dict):
            return payload
    return None


__all__ = ["extract_json_object"]
