"""Shared streaming renderer for research/copywriting CLI commands."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import typer

from stone_cli.errors import CliError
from stone_cli.output import console, print_json
from stone_cli.sse import SSEFrame


def render_generation(frames: Iterator[SSEFrame], *, as_json: bool) -> dict[str, Any]:
    parts: list[str] = []
    meta: dict[str, Any] = {}
    done: dict[str, Any] = {}
    for frame in frames:
        if frame.event == "meta":
            meta = frame.data
        elif frame.event == "token":
            delta = str(frame.data.get("delta", ""))
            parts.append(delta)
            if not as_json:
                typer.echo(delta, nl=False)
        elif frame.event == "ping":
            continue
        elif frame.event == "done":
            done = frame.data
        elif frame.event == "error":
            if not as_json:
                typer.echo()
            raise CliError(
                str(frame.data.get("message", "generation failed")),
                code=frame.data.get("code"),
            )

    if not done:
        if not as_json:
            typer.echo()
        raise CliError("stream ended unexpectedly", code="stream_incomplete")

    payload = {**meta, **done, "content": "".join(parts)}
    if as_json:
        print_json(payload)
    else:
        typer.echo()
        console.print(
            f"resultId={done.get('result_id')} "
            f"taskId={meta.get('task_id')} "
            f"searchDegraded={done.get('search_degraded')}",
            style="dim",
        )
    return payload
