"""`stone auth` commands (API Key only; no password login)."""

from __future__ import annotations

import typer

from stone_cli.client import ApiClient
from stone_cli.commands.common import handle_errors
from stone_cli.config import Config, clear_api_key, load_config, save_config
from stone_cli.output import console, mask_key

auth_app = typer.Typer(help="Configure and inspect the CLI API Key.")


@auth_app.command("set-key")
def set_key(
    key: str | None = typer.Option(None, "--key", help="API Key (prompts if omitted)"),
) -> None:
    with handle_errors():
        candidate = key or typer.prompt("API Key", hide_input=True)
        candidate = candidate.strip()
        config = load_config()
        probe = Config(base_url=config.base_url, api_key=candidate)
        with ApiClient(probe) as client:
            user = client.me()
        save_config(Config(base_url=config.base_url, api_key=candidate))
        console.print(f"saved api_key={mask_key(candidate)} for user={user.get('username')}")


@auth_app.command("status")
def status() -> None:
    with handle_errors():
        config = load_config()
        if not config.api_key:
            console.print("not configured: run `stone auth set-key`")
            raise typer.Exit(code=1)
        with ApiClient(config) as client:
            user = client.me()
        console.print(f"base_url={config.base_url}")
        console.print(f"api_key={mask_key(config.api_key)}")
        console.print(f"username={user.get('username')}")
        console.print(f"role={user.get('role')}")
        console.print(f"scopes={', '.join(user.get('scopes', []))}")


@auth_app.command("clear")
def clear() -> None:
    with handle_errors():
        config = clear_api_key(load_config())
        console.print(f"api_key cleared (base_url={config.base_url})")
