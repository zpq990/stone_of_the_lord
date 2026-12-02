from __future__ import annotations

import httpx
import pytest
import respx

from stone_cli.client import ApiClient
from stone_cli.config import Config
from stone_cli.errors import CliError


@respx.mock
def test_client_raises_structured_error():
    respx.get("http://testserver/api/v1/auth/me").mock(
        return_value=httpx.Response(
            401,
            json={
                "code": "api_key_expired",
                "message": "API Key has expired",
                "trace_id": "trace-1",
            },
        )
    )
    with ApiClient(Config(base_url="http://testserver", api_key="sk-x")) as client:
        with pytest.raises(CliError) as exc_info:
            client.me()
    error = exc_info.value
    assert error.code == "api_key_expired"
    assert error.status_code == 401
    assert error.trace_id == "trace-1"


@respx.mock
def test_client_returns_json():
    respx.get("http://testserver/api/v1/auth/me").mock(
        return_value=httpx.Response(200, json={"username": "alice", "role": "user"})
    )
    with ApiClient(Config(base_url="http://testserver", api_key="sk-x")) as client:
        assert client.me()["username"] == "alice"
