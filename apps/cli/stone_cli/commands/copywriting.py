"""`stone copywriting` commands."""

from __future__ import annotations

from typing import Any

import typer

from stone_cli.commands.common import client_from_config, handle_errors
from stone_cli.commands.generation import render_generation
from stone_cli.output import print_json, print_table

copywriting_app = typer.Typer(help="Copywriting: generate streamed copy and browse history.")


@copywriting_app.command("create")
def copywriting_create(
    purpose: str = typer.Argument(..., help="Copy purpose"),
    style: str | None = typer.Option(None, "--style"),
    audience: str | None = typer.Option(None, "--audience"),
    platforms: str | None = typer.Option(None, "--platforms", help="Comma separated"),
    model: str | None = typer.Option(None, "--model"),
    no_search: bool = typer.Option(False, "--no-search"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        payload: dict[str, Any] = {"purpose": purpose, "useSearch": not no_search}
        if style:
            payload["style"] = style
        if audience:
            payload["audience"] = audience
        if platforms:
            payload["platforms"] = [item.strip() for item in platforms.split(",") if item.strip()]
        if model:
            payload["model"] = model
        with client_from_config() as client:
            render_generation(
                client.stream("POST", "/agents/copywriting", json=payload),
                as_json=as_json,
            )


@copywriting_app.command("list")
def copywriting_list(
    limit: int = typer.Option(20, "--limit", min=1, max=100),
    cursor: str | None = typer.Option(None, "--cursor"),
    q: str | None = typer.Option(None, "--q"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        params = {
            key: value
            for key, value in {"limit": limit, "cursor": cursor, "q": q}.items()
            if value is not None
        }
        with client_from_config() as client:
            page = client.list_copywriting(params)
        if as_json:
            print_json(page)
            return
        rows = [
            [
                str(item.get("id")),
                str(item.get("purpose")),
                str(item.get("style") or ""),
                str(item.get("createdAt")),
            ]
            for item in page.get("items", [])
        ]
        print_table("Copywriting", ["ID", "Purpose", "Style", "Created"], rows)
        if page.get("nextCursor"):
            typer.echo(f"nextCursor={page['nextCursor']}")


@copywriting_app.command("get")
def copywriting_get(
    copy_id: str = typer.Argument(...),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        with client_from_config() as client:
            item = client.get_copywriting(copy_id)
        if as_json:
            print_json(item)
            return
        typer.echo(item.get("contentMd", ""))
        typer.echo(f"id={item.get('id')} purpose={item.get('purpose')}", err=True)
