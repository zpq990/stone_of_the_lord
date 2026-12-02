"""Rich output helpers."""

from __future__ import annotations

import json
from typing import Any

from rich.console import Console
from rich.table import Table

console = Console()


def print_json(payload: Any) -> None:
    console.print_json(json.dumps(payload, ensure_ascii=False))


def print_table(title: str, columns: list[str], rows: list[list[str]]) -> None:
    table = Table(title=title)
    for column in columns:
        table.add_column(column)
    for row in rows:
        table.add_row(*row)
    console.print(table)


def mask_key(key: str | None) -> str:
    if not key:
        return "(none)"
    return key[:11] + "..." if len(key) > 11 else key
