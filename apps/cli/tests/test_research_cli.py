from __future__ import annotations

import httpx
import pytest
import respx
from typer.testing import CliRunner

from stone_cli.main import app

runner = CliRunner()

SUCCESS_SSE = (
    'event: meta\ndata: {"task_id":"t1","model":"llm/mock","type":"research"}\n\n'
    'event: token\ndata: {"delta":"你好","index":0}\n\n'
    'event: token\ndata: {"delta":"世界","index":1}\n\n'
    'event: done\ndata: {"task_id":"t1","result_id":"r1",'
    '"finish_reason":"stop","search_degraded":false}\n\n'
)


@pytest.fixture(autouse=True)
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("STONE_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv("STONE_API_URL", "http://testserver")
    monkeypatch.setenv("STONE_API_KEY", "sk-test")


@respx.mock
def test_research_streams_tokens():
    respx.post("http://testserver/api/v1/agents/research").mock(
        return_value=httpx.Response(
            200, content=SUCCESS_SSE.encode(), headers={"content-type": "text/event-stream"}
        )
    )
    result = runner.invoke(app, ["research", "create", "AI 趋势"])
    assert result.exit_code == 0, result.output
    assert "你好" in result.output
    assert "世界" in result.output
    assert "resultId=r1" in result.output


@respx.mock
def test_research_error_exits_nonzero():
    body = (
        'event: meta\ndata: {"task_id":"t1","model":"llm/mock","type":"research"}\n\n'
        'event: error\ndata: {"code":"upstream_error","message":"boom","retryable":true}\n\n'
    )
    respx.post("http://testserver/api/v1/agents/research").mock(
        return_value=httpx.Response(
            200, content=body.encode(), headers={"content-type": "text/event-stream"}
        )
    )
    result = runner.invoke(app, ["research", "create", "AI 趋势"])
    assert result.exit_code == 1
    assert "boom" in result.output


@respx.mock
def test_research_list_and_get():
    respx.get("http://testserver/api/v1/agents/research").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "r1",
                        "title": "报告",
                        "contentMd": "# hi",
                        "citations": [],
                        "sources": [],
                        "createdAt": "2026-12-01T00:00:00Z",
                    }
                ],
                "nextCursor": None,
                "hasMore": False,
            },
        )
    )
    result = runner.invoke(app, ["research", "list"])
    assert result.exit_code == 0, result.output
    assert "报告" in result.output

    respx.get("http://testserver/api/v1/agents/research/r1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "r1",
                "title": "报告",
                "topic": "x",
                "summary": "",
                "contentMd": "# hi",
                "citations": [],
                "sources": [],
                "createdAt": "2026-12-01T00:00:00Z",
            },
        )
    )
    result = runner.invoke(app, ["research", "get", "r1"])
    assert result.exit_code == 0, result.output
    assert "# hi" in result.output
