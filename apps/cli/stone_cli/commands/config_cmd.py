"""`stone config` commands."""

from __future__ import annotations

import typer

from stone_cli.commands.common import handle_errors
from stone_cli.config import Config, load_config, save_config
from stone_cli.output import console, mask_key

config_app = typer.Typer(help="Manage CLI configuration.")


@config_app.command("set-url")
def set_url(url: str = typer.Argument(..., help="Server base URL")) -> None:
    with handle_errors():
        config = load_config()
        save_config(Config(base_url=url.rstrip("/"), api_key=config.api_key))
        console.print(f"base_url={url.rstrip('/')}")


@config_app.command("show")
def show() -> None:
    with handle_errors():
        config = load_config()
        console.print(f"base_url={config.base_url}")
        console.print(f"api_key={mask_key(config.api_key)}")
