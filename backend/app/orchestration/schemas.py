"""Gateway dispatch request schema."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.common.schemas import CamelModel


class DispatchRequest(CamelModel):
    input: str = Field(min_length=1, max_length=2000)
    intent: str | None = None
    intents: list[str] | None = None
    response_mode: Literal["auto", "sync", "stream", "async", "aggregate"] = "auto"
    payload: dict[str, Any] = Field(default_factory=dict)
