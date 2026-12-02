"""`stone models` command."""

from __future__ import annotations

import typer

from stone_cli.commands.common import client_from_config, handle_errors
from stone_cli.output import print_json, print_table

models_app = typer.Typer(help="List available LLM models.")


@models_app.command("list")
def models_list(as_json: bool = typer.Option(False, "--json")) -> None:
    with handle_errors():
        with client_from_config() as client:
            models = client.list_models()
        if as_json:
            print_json(models)
            return
        rows = [
            [
                str(item.get("id")),
                str(item.get("provider")),
                ",".join(item.get("defaultFor", [])),
                "yes" if item.get("default") else "",
            ]
            for item in models
        ]
        print_table("Models", ["ID", "Provider", "Default for", "Default"], rows)
