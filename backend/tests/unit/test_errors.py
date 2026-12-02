from __future__ import annotations

from pydantic import BaseModel


class EchoIn(BaseModel):
    name: str


async def test_not_found_envelope_has_trace_id(client):
    response = await client.get("/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "not_found"
    assert body["trace_id"]
    assert response.headers["X-Trace-Id"] == body["trace_id"]


async def test_validation_error_maps_to_400(app, client):
    async def echo(payload: EchoIn) -> dict[str, str]:
        return {"name": payload.name}

    app.post("/_test/validate")(echo)
    response = await client.post("/_test/validate", json={})
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["details"][0]["field"] == "name"
    assert body["trace_id"]
