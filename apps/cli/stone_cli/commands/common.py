"""Shared CLI command helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import typer

from stone_cli.client import ApiClient
from stone_cli.config import Config, load_config
from stone_cli.errors import CliError


@contextmanager
def handle_errors() -> Iterator[None]:
    try:
        yield
    except CliError as exc:
        typer.secho(f"Error: {exc.render()}", fg="red", err=True)
        raise typer.Exit(code=1) from exc


def require_config() -> Config:
    config = load_config()
    if not config.api_key:
        raise CliError(
            "No API Key configured. Run `stone auth set-key` first.",
            code="missing_api_key",
        )
    return config


def client_from_config(config: Config | None = None) -> ApiClient:
    return ApiClient(config or require_config())
