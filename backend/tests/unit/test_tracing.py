from __future__ import annotations


async def test_health_ok(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_trace_id_is_generated(client):
    response = await client.get("/health")
    trace_id = response.headers.get("X-Trace-Id")
    assert trace_id
    assert len(trace_id) == 32


async def test_trace_id_is_echoed(client):
    response = await client.get("/health", headers={"X-Trace-Id": "trace-abc"})
    assert response.headers["X-Trace-Id"] == "trace-abc"
