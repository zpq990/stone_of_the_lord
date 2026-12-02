from __future__ import annotations


async def test_gateway_route_uses_rules(env, create_user, login):
    await create_user("rachel")
    result = await login("rachel")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    sales = await env.client.post(
        "/api/v1/gateway/route", headers=headers, json={"input": "明天去拜访客户"}
    )
    assert sales.status_code == 200, sales.text
    assert sales.json()["intent"] == "sales"
    assert sales.json()["layer"] == "rule"

    fallback = await env.client.post(
        "/api/v1/gateway/route", headers=headers, json={"input": "今天天气不错"}
    )
    assert fallback.status_code == 200
    assert fallback.json()["intent"] == "general"
    assert fallback.json()["layer"] == "fallback"


async def test_gateway_route_requires_auth(env):
    response = await env.client.post("/api/v1/gateway/route", json={"input": "拜访客户"})
    assert response.status_code == 401
