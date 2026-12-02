"""Case conversion helpers for the API boundary."""

from __future__ import annotations

import re
from typing import Any

_FIRST_CAP = re.compile(r"(.)([A-Z][a-z]+)")
_ALL_CAP = re.compile(r"([a-z0-9])([A-Z])")


def to_camel(value: str) -> str:
    return re.sub(r"_([a-zA-Z0-9])", lambda m: m.group(1).upper(), value)


def to_snake(value: str) -> str:
    step = _FIRST_CAP.sub(r"\1_\2", value)
    return _ALL_CAP.sub(r"\1_\2", step).lower()


def camelize(value: Any) -> Any:
    if isinstance(value, dict):
        return {to_camel(str(key)): camelize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [camelize(item) for item in value]
    return value
