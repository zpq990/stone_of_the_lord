"""CLI configuration (TOML in the user config dir)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

import tomli_w
from platformdirs import user_config_dir

APP_NAME = "stone"


def config_path() -> Path:
    override = os.environ.get("STONE_CONFIG")
    if override:
        return Path(override).expanduser()
    return Path(user_config_dir(APP_NAME, "stone-agent")) / "config.toml"


@dataclass(frozen=True)
class Config:
    base_url: str = "http://127.0.0.1:9560"
    api_key: str | None = None


def load_config() -> Config:
    path = config_path()
    data: dict[str, object] = {}
    if path.is_file():
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    base_url = os.environ.get("STONE_API_URL") or str(data.get("base_url", Config.base_url))
    api_key = os.environ.get("STONE_API_KEY") or data.get("api_key")
    return Config(base_url=base_url, api_key=api_key if isinstance(api_key, str) else None)


def save_config(config: Config) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {"base_url": config.base_url}
    if config.api_key:
        payload["api_key"] = config.api_key
    with path.open("wb") as handle:
        tomli_w.dump(payload, handle)
    try:
        path.chmod(0o600)
    except OSError:  # pragma: no cover - Windows may ignore POSIX modes
        pass
    return path


def clear_api_key(config: Config) -> Config:
    updated = replace(config, api_key=None)
    save_config(updated)
    return updated
