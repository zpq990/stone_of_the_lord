"""`stone research` commands."""

from __future__ import annotations

from typing import Any

import typer

from stone_cli.commands.common import client_from_config, handle_errors
from stone_cli.commands.generation import render_generation
from stone_cli.output import print_json, print_table

research_app = typer.Typer(help="Research: generate streamed reports and browse history.")


@research_app.command("create")
def research_create(
    topic: str = typer.Argument(..., help="Research topic"),
    model: str | None = typer.Option(None, "--model"),
    no_search: bool = typer.Option(False, "--no-search"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        payload: dict[str, Any] = {"topic": topic, "useSearch": not no_search}
        if model:
            payload["model"] = model
        with client_from_config() as client:
            render_generation(
                client.stream("POST", "/agents/research", json=payload),
                as_json=as_json,
            )


@research_app.command("list")
def research_list(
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
            page = client.list_research(params)
        if as_json:
            print_json(page)
            return
        rows = [
            [str(item.get("id")), str(item.get("title")), str(item.get("createdAt"))]
            for item in page.get("items", [])
        ]
        print_table("Research reports", ["ID", "Title", "Created"], rows)
        if page.get("nextCursor"):
            typer.echo(f"nextCursor={page['nextCursor']}")


@research_app.command("get")
def research_get(
    report_id: str = typer.Argument(...),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        with client_from_config() as client:
            report = client.get_research(report_id)
        if as_json:
            print_json(report)
            return
        typer.echo(report.get("contentMd", ""))
        typer.echo(f"id={report.get('id')} title={report.get('title')}", err=True)
