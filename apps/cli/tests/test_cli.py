from __future__ import annotations

from typer.testing import CliRunner

from stone_cli.main import app

runner = CliRunner()


def test_help_lists_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "auth" in result.output
    assert "sales" in result.output


def test_auth_status_without_key_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("STONE_CONFIG", str(tmp_path / "config.toml"))
    result = runner.invoke(app, ["auth", "status"])
    assert result.exit_code == 1
    assert "not configured" in result.output
