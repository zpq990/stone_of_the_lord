"""Stone Agent CLI entry point."""

from __future__ import annotations

import typer

from stone_cli.commands.auth import auth_app
from stone_cli.commands.config_cmd import config_app
from stone_cli.commands.copywriting import copywriting_app
from stone_cli.commands.models import models_app
from stone_cli.commands.research import research_app
from stone_cli.commands.sales import sales_app

app = typer.Typer(
    help="Stone Agent CLI (M0).",
    no_args_is_help=True,
)
app.add_typer(config_app, name="config")
app.add_typer(auth_app, name="auth")
app.add_typer(sales_app, name="sales")
app.add_typer(research_app, name="research")
app.add_typer(copywriting_app, name="copywriting")
app.add_typer(models_app, name="models")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
