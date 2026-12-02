from __future__ import annotations

import httpx
import pytest
import respx
from typer.testing import CliRunner

from stone_cli.main import app

runner = CliRunner()

SUCCESS_SSE = (
    'event: meta\ndata: {"task_id":"t2","model":"llm/mock","type":"copywriting"}\n\n'
    'event: token\ndata: {"delta":"新品","index":0}\n\n'
    'event: done\ndata: {"task_id":"t2","result_id":"c1",'
    '"finish_reason":"stop","search_degraded":false}\n\n'
)


@pytest.fixture(autouse=True)
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("STONE_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv("STONE_API_URL", "http://testserver")
    monkeypatch.setenv("STONE_API_KEY", "sk-test")


@respx.mock
def test_copywriting_streams_and_sends_platforms():
    route = respx.post("http://testserver/api/v1/agents/copywriting").mock(
        return_value=httpx.Response(
            200, content=SUCCESS_SSE.encode(), headers={"content-type": "text/event-stream"}
        )
    )
    result = runner.invoke(
        app,
        [
            "copywriting",
            "create",
            "新品推广",
            "--style",
            "轻松",
            "--audience",
            "老客户",
            "--platforms",
            "朋友圈,小红书",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "新品" in result.output
    import json

    body = json.loads(route.calls[0].request.content)
    assert body["platforms"] == ["朋友圈", "小红书"]
    assert body["useSearch"] is True
