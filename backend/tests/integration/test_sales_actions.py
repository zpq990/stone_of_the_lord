from __future__ import annotations

import json
from typing import Any

from app.llm.mock import MockLLMClient


def _set_plan(env, payload: dict[str, Any]) -> None:
    env.app.state.sales_action_service.planner.llm_client = MockLLMClient(
        tokens=[json.dumps(payload)]
    )


def _auth(tokens: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


async def _create_card(client, headers: dict[str, str], name: str) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/agents/sales/cards", headers=headers, json={"name": name}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_plan_and_confirm_create_card(env, create_user, login) -> None:
    await create_user("nl-card")
    headers = _auth(await login("nl-card"))
    _set_plan(
        env,
        {
            "action": "create_card",
            "confidence": 0.95,
            "fields": {"name": "张三", "company": "甲公司", "tags": ["vip"]},
        },
    )

    planned = await env.client.post(
        "/api/v1/agents/sales/actions/plan",
        headers=headers,
        json={"input": "给张三创建一张名片，公司是甲公司"},
    )
    assert planned.status_code == 200, planned.text
    body = planned.json()
    assert body["status"] == "needs_confirmation"
    assert body["action"] == "create_card"
    assert body["actionLabel"] == "创建客户名片"
    labels = [item["label"] for item in body["preview"]]
    assert "客户姓名" in labels
    assert "公司" in labels

    confirmed = await env.client.post(
        f"/api/v1/agents/sales/actions/{body['pendingActionId']}/confirm",
        headers={**headers, "Idempotency-Key": "nl-card-confirm"},
    )
    assert confirmed.status_code == 201, confirmed.text
    result = confirmed.json()
    assert result["status"] == "created"
    assert result["entity"]["name"] == "张三"
    assert result["links"]["entityUrl"] == f"/sales/cards/{result['entity']['id']}"

    listed = await env.client.get("/api/v1/agents/sales/cards", headers=headers)
    assert listed.status_code == 200
    assert [item["name"] for item in listed.json()["items"]] == ["张三"]


async def test_plan_and_confirm_visit_and_record(env, create_user, login) -> None:
    await create_user("nl-visit")
    headers = _auth(await login("nl-visit"))
    card = await _create_card(env.client, headers, "李四")

    _set_plan(
        env,
        {
            "action": "create_visit",
            "confidence": 0.9,
            "customerName": "李四",
            "fields": {
                "plannedAt": "2026-12-09T10:00:00+08:00",
                "location": "客户办公室",
                "purpose": "续约沟通",
            },
        },
    )
    planned = await env.client.post(
        "/api/v1/agents/sales/actions/plan",
        headers=headers,
        json={"input": "下周三上午十点去李四办公室聊续约"},
    )
    assert planned.status_code == 200, planned.text
    visit_plan = planned.json()
    assert visit_plan["status"] == "needs_confirmation"
    assert any(item["label"] == "拜访时间" for item in visit_plan["preview"])

    confirmed = await env.client.post(
        f"/api/v1/agents/sales/actions/{visit_plan['pendingActionId']}/confirm",
        headers={**headers, "Idempotency-Key": "nl-visit-confirm"},
    )
    assert confirmed.status_code == 201, confirmed.text
    assert confirmed.json()["entity"]["customerId"] == card["id"]
    visits = await env.client.get(
        "/api/v1/agents/sales/visits", headers=headers, params={"customerId": card["id"]}
    )
    assert len(visits.json()["items"]) == 1

    _set_plan(
        env,
        {
            "action": "create_record",
            "confidence": 0.9,
            "customerName": "李四",
            "fields": {"content": "电话沟通续约细节", "result": "同意下周面谈"},
        },
    )
    planned = await env.client.post(
        "/api/v1/agents/sales/actions/plan",
        headers=headers,
        json={"input": "记一下和李四的电话沟通，同意下周面谈"},
    )
    record_plan = planned.json()
    assert record_plan["status"] == "needs_confirmation"
    confirmed = await env.client.post(
        f"/api/v1/agents/sales/actions/{record_plan['pendingActionId']}/confirm",
        headers={**headers, "Idempotency-Key": "nl-record-confirm"},
    )
    assert confirmed.status_code == 201, confirmed.text
    records = await env.client.get(
        "/api/v1/agents/sales/records", headers=headers, params={"customerId": card["id"]}
    )
    assert records.json()["items"][0]["content"] == "电话沟通续约细节"


async def test_query_cards_is_user_isolated(env, create_user, login) -> None:
    await create_user("nl-query-a")
    await create_user("nl-query-b")
    headers_a = _auth(await login("nl-query-a"))
    headers_b = _auth(await login("nl-query-b"))
    card_a = await _create_card(env.client, headers_a, "张三")
    await _create_card(env.client, headers_b, "张三")

    _set_plan(env, {"action": "query_cards", "confidence": 0.9, "fields": {"q": "张三"}})
    response = await env.client.post(
        "/api/v1/agents/sales/actions/plan",
        headers=headers_a,
        json={"input": "查一下张三"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert [item["id"] for item in body["items"]] == [card_a["id"]]


async def test_ambiguous_customer_can_be_resolved_with_id(env, create_user, login) -> None:
    await create_user("nl-ambiguous")
    headers = _auth(await login("nl-ambiguous"))
    first = await _create_card(env.client, headers, "王五")
    second = await _create_card(env.client, headers, "王五")

    _set_plan(
        env,
        {
            "action": "create_visit",
            "confidence": 0.9,
            "customerName": "王五",
            "fields": {"plannedAt": "2026-12-10T09:00:00+08:00"},
        },
    )
    response = await env.client.post(
        "/api/v1/agents/sales/actions/plan",
        headers=headers,
        json={"input": "拜访王五"},
    )
    body = response.json()
    assert body["status"] == "needs_clarification"
    assert {item["id"] for item in body["candidates"]} == {first["id"], second["id"]}

    resolved = await env.client.post(
        "/api/v1/agents/sales/actions/plan",
        headers=headers,
        json={
            "input": "拜访王五",
            "clientContext": {"customerId": second["id"], "timeZone": "Asia/Shanghai"},
        },
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "needs_confirmation"
    assert resolved.json()["summary"].endswith("创建拜访计划：2026-12-10 09:00")


async def test_unknown_customer_returns_clarification(env, create_user, login) -> None:
    await create_user("nl-unknown")
    headers = _auth(await login("nl-unknown"))
    _set_plan(
        env,
        {
            "action": "create_record",
            "confidence": 0.9,
            "customerName": "不存在的人",
            "fields": {"content": "沟通"},
        },
    )
    response = await env.client.post(
        "/api/v1/agents/sales/actions/plan",
        headers=headers,
        json={"input": "记录和不存在的人的沟通"},
    )
    body = response.json()
    assert body["status"] == "needs_clarification"
    assert "未找到客户" in body["message"]


async def test_pending_action_expiry_and_cancel(env, create_user, login) -> None:
    await create_user("nl-expiry")
    user = await login("nl-expiry")
    headers = _auth(user)
    _set_plan(
        env,
        {"action": "create_card", "confidence": 0.9, "fields": {"name": "赵六"}},
    )

    planned = (
        await env.client.post(
            "/api/v1/agents/sales/actions/plan",
            headers=headers,
            json={"input": "创建赵六"},
        )
    ).json()
    await env.redis.delete(f"sales:action:{user['user']['id']}:{planned['pendingActionId']}")
    expired = await env.client.post(
        f"/api/v1/agents/sales/actions/{planned['pendingActionId']}/confirm",
        headers={**headers, "Idempotency-Key": "nl-expired"},
    )
    assert expired.status_code == 409
    assert expired.json()["code"] == "action_expired"

    planned = (
        await env.client.post(
            "/api/v1/agents/sales/actions/plan",
            headers=headers,
            json={"input": "创建赵六"},
        )
    ).json()
    cancelled = await env.client.post(
        f"/api/v1/agents/sales/actions/{planned['pendingActionId']}/cancel",
        headers=headers,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    confirmed = await env.client.post(
        f"/api/v1/agents/sales/actions/{planned['pendingActionId']}/confirm",
        headers={**headers, "Idempotency-Key": "nl-cancelled"},
    )
    assert confirmed.status_code == 409


async def test_double_confirm_and_idempotent_replay(env, create_user, login) -> None:
    await create_user("nl-double")
    headers = _auth(await login("nl-double"))
    _set_plan(
        env,
        {"action": "create_card", "confidence": 0.9, "fields": {"name": "孙七"}},
    )
    planned = (
        await env.client.post(
            "/api/v1/agents/sales/actions/plan",
            headers=headers,
            json={"input": "创建孙七"},
        )
    ).json()
    url = f"/api/v1/agents/sales/actions/{planned['pendingActionId']}/confirm"

    first = await env.client.post(
        url, headers={**headers, "Idempotency-Key": "same-key"}
    )
    replay = await env.client.post(
        url, headers={**headers, "Idempotency-Key": "same-key"}
    )
    assert first.status_code == 201
    assert replay.status_code == 201
    assert first.json() == replay.json()

    second = await env.client.post(
        url, headers={**headers, "Idempotency-Key": "another-key"}
    )
    assert second.status_code == 409
    assert second.json()["code"] == "action_expired"


async def test_cross_user_customer_id_is_not_accepted(env, create_user, login) -> None:
    await create_user("nl-owner")
    await create_user("nl-attacker")
    owner_headers = _auth(await login("nl-owner"))
    attacker_headers = _auth(await login("nl-attacker"))
    card = await _create_card(env.client, owner_headers, "私有客户")

    _set_plan(
        env,
        {
            "action": "create_record",
            "confidence": 0.9,
            "fields": {"content": "越权记录"},
        },
    )
    response = await env.client.post(
        "/api/v1/agents/sales/actions/plan",
        headers=attacker_headers,
        json={
            "input": "给这个客户记录拜访",
            "clientContext": {"customerId": card["id"]},
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "needs_clarification"


async def test_plan_requires_authentication(env) -> None:
    response = await env.client.post(
        "/api/v1/agents/sales/actions/plan", json={"input": "创建张三"}
    )
    assert response.status_code == 401


async def test_service_token_cannot_run_interactive_actions(env) -> None:
    token, _ = await env.app.state.auth_service.issue_service_token("nl-service")
    response = await env.client.post(
        "/api/v1/agents/sales/actions/plan",
        headers={"Authorization": f"Bearer {token}"},
        json={"input": "创建张三"},
    )
    assert response.status_code == 403
