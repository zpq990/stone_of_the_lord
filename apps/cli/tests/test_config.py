from __future__ import annotations

from stone_cli.config import Config, clear_api_key, load_config, save_config


def test_config_roundtrip(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    monkeypatch.setenv("STONE_CONFIG", str(path))

    save_config(Config(base_url="http://127.0.0.1:9560", api_key="sk-abc"))
    loaded = load_config()
    assert loaded.base_url == "http://127.0.0.1:9560"
    assert loaded.api_key == "sk-abc"

    cleared = clear_api_key(loaded)
    assert cleared.api_key is None
    assert load_config().api_key is None


def test_env_overrides_config(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    monkeypatch.setenv("STONE_CONFIG", str(path))
    save_config(Config(base_url="http://127.0.0.1:9560", api_key="sk-abc"))

    monkeypatch.setenv("STONE_API_URL", "http://example.test")
    monkeypatch.setenv("STONE_API_KEY", "sk-env")
    loaded = load_config()
    assert loaded.base_url == "http://example.test"
    assert loaded.api_key == "sk-env"
