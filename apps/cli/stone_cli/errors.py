"""CLI error type and rendering."""

from __future__ import annotations


class CliError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        trace_id: str | None = None,
    ) -> None:
        self.message = message
        self.code = code
        self.status_code = status_code
        self.trace_id = trace_id
        super().__init__(message)

    def render(self) -> str:
        parts = [self.message]
        if self.code:
            parts.append(f"[{self.code}]")
        if self.status_code:
            parts.append(f"(HTTP {self.status_code})")
        if self.trace_id:
            parts.append(f"trace_id={self.trace_id}")
        return " ".join(parts)
