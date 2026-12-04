from __future__ import annotations

from app.gateway.classifier import Classification
from app.gateway.rules import GatewayRouter, RuleRouter


class _FakeClassifier:
    async def classify(self, text: str) -> Classification:
        return Classification(intent="research", confidence=0.9)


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


async def test_gateway_route_suggests_multi_intent(env, create_user, login):
    await create_user("multi_user")
    result = await login("multi_user")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    multi = await env.client.post(
        "/api/v1/gateway/route",
        headers=headers,
        json={"input": "调研 AI CRM 趋势并写一条文案"},
    )
    assert multi.status_code == 200, multi.text
    payload = multi.json()
    assert payload["intents"] == ["research", "copywriting"]
    assert payload["intent"] in {"research", "copywriting"}
    assert payload["layer"] == "rule"

    longer_product = await env.client.post(
        "/api/v1/gateway/route",
        headers=headers,
        json={"input": "调研 AI CRM 趋势并写一条朋友圈文案"},
    )
    assert longer_product.status_code == 200, longer_product.text
    assert longer_product.json()["intents"] == ["research", "copywriting"]
    assert longer_product.json()["intent"] in {"research", "copywriting"}

    for single_input in ("帮我调研 AI CRM 趋势", "写一条朋友圈文案"):
        single = await env.client.post(
            "/api/v1/gateway/route",
            headers=headers,
            json={"input": single_input},
        )
        assert single.status_code == 200, single.text
        assert single.json()["intents"] is None

    sales = await env.client.post(
        "/api/v1/gateway/route",
        headers=headers,
        json={"input": "整理拜访计划前先调研竞品，再写一条朋友圈文案"},
    )
    assert sales.status_code == 200, sales.text
    assert sales.json()["intent"] == "sales"
    assert sales.json()["intents"] is None

    orchestration = await env.client.post(
        "/api/v1/gateway/route",
        headers=headers,
        json={"input": "用客户数据调研竞品并写一条文案"},
    )
    assert orchestration.status_code == 200, orchestration.text
    assert orchestration.json()["intent"] == "orchestration"
    assert orchestration.json()["intents"] is None


async def test_gateway_route_uses_llm_fallback(env, create_user, login):
    await create_user("llm_user")
    result = await login("llm_user")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}
    env.app.state.gateway_router = GatewayRouter(
        RuleRouter.from_yaml(env.app.state.settings.routing_rules_path),
        classifier=_FakeClassifier(),
        confidence_threshold=0.6,
    )

    response = await env.client.post(
        "/api/v1/gateway/route",
        headers=headers,
        json={"input": "帮我看看这个行业的最新趋势"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["intent"] == "research"
    assert response.json()["layer"] == "llm"
    assert response.json()["confidence"] == 0.9


async def test_gateway_route_requires_auth(env):
    response = await env.client.post("/api/v1/gateway/route", json={"input": "拜访客户"})
    assert response.status_code == 401
