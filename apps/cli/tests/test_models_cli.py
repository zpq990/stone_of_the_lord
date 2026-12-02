from __future__ import annotations

import httpx
import respx
from typer.testing import CliRunner

from stone_cli.main import app

runner = CliRunner()


@respx.mock
def test_models_list(tmp_path, monkeypatch):
    monkeypatch.setenv("STONE_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv("STONE_API_URL", "http://testserver")
    monkeypatch.setenv("STONE_API_KEY", "sk-test")
    respx.get("http://testserver/api/v1/models").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "llm/deepseek-v4-pro",
                    "provider": "opencode",
                    "defaultFor": ["research", "copywriting"],
                    "default": True,
                }
            ],
        )
    )
    result = runner.invoke(app, ["models", "list"])
    assert result.exit_code == 0, result.output
    assert "llm/deepseek-v4-pro" in result.output
