from __future__ import annotations

from sqlalchemy import func, select

from app.data_layer.models.ops import EventLog


async def test_sales_card_crud_and_events(env, create_user, login):
    await create_user("henry")
    result = await login("henry")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    created = await env.client.post(
        "/api/v1/agents/sales/cards",
        headers=headers,
        json={"name": "张总", "company": "ACME", "tags": ["vip"]},
    )
    assert created.status_code == 201, created.text
    card = created.json()
    assert card["name"] == "张总"
    assert card["version"] == 1

    listed = await env.client.get("/api/v1/agents/sales/cards", headers=headers)
    assert listed.status_code == 200, listed.text
    page = listed.json()
    assert page["items"][0]["id"] == card["id"]
    assert page["hasMore"] is False

    fetched = await env.client.get(f"/api/v1/agents/sales/cards/{card['id']}", headers=headers)
    assert fetched.status_code == 200

    updated = await env.client.patch(
        f"/api/v1/agents/sales/cards/{card['id']}",
        headers=headers,
        json={"version": card["version"], "phone": "13800000000"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2
    assert updated.json()["phone"] == "13800000000"

    stale = await env.client.patch(
        f"/api/v1/agents/sales/cards/{card['id']}",
        headers=headers,
        json={"version": 1, "phone": "13900000000"},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "version_conflict"

    async with env.session_factory() as session:
        event_count = await session.scalar(select(func.count()).select_from(EventLog))
    assert event_count >= 2


async def test_sales_card_is_user_isolated(env, create_user, login):
    await create_user("ivan")
    await create_user("judy")
    ivan_headers = {"Authorization": f"Bearer {(await login('ivan'))['accessToken']}"}
    judy_headers = {"Authorization": f"Bearer {(await login('judy'))['accessToken']}"}

    created = await env.client.post(
        "/api/v1/agents/sales/cards",
        headers=ivan_headers,
        json={"name": "ivan-card"},
    )
    card_id = created.json()["id"]

    hidden = await env.client.get(f"/api/v1/agents/sales/cards/{card_id}", headers=judy_headers)
    assert hidden.status_code == 404
    assert hidden.json()["code"] == "not_found"

    judy_list = await env.client.get("/api/v1/agents/sales/cards", headers=judy_headers)
    assert judy_list.status_code == 200
    assert judy_list.json()["items"] == []


async def test_idempotency_replays_original_response(env, create_user, login):
    await create_user("kate")
    result = await login("kate")
    headers = {
        "Authorization": f"Bearer {result['accessToken']}",
        "Idempotency-Key": "create-card-001",
    }
    payload = {"name": "idempotent-card"}

    first = await env.client.post("/api/v1/agents/sales/cards", headers=headers, json=payload)
    second = await env.client.post("/api/v1/agents/sales/cards", headers=headers, json=payload)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json() == second.json()

    listed = await env.client.get(
        "/api/v1/agents/sales/cards",
        headers={"Authorization": headers["Authorization"]},
    )
    assert len(listed.json()["items"]) == 1


async def test_visits_and_records(env, create_user, login):
    await create_user("laura")
    result = await login("laura")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    card = (
        await env.client.post("/api/v1/agents/sales/cards", headers=headers, json={"name": "客户A"})
    ).json()

    visit = await env.client.post(
        "/api/v1/agents/sales/visits",
        headers=headers,
        json={
            "customerId": card["id"],
            "plannedAt": "2026-12-05T10:00:00Z",
            "purpose": "首次拜访",
        },
    )
    assert visit.status_code == 201, visit.text
    visit_body = visit.json()
    assert visit_body["status"] == "planned"

    visits = await env.client.get(
        f"/api/v1/agents/sales/visits?customerId={card['id']}", headers=headers
    )
    assert visits.status_code == 200
    assert len(visits.json()["items"]) == 1

    moved = await env.client.patch(
        f"/api/v1/agents/sales/visits/{visit_body['id']}",
        headers=headers,
        json={"version": visit_body["version"], "status": "visited"},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["status"] == "visited"

    record = await env.client.post(
        "/api/v1/agents/sales/records",
        headers=headers,
        json={
            "customerId": card["id"],
            "planId": visit_body["id"],
            "content": "沟通顺利，约定下周回访",
        },
    )
    assert record.status_code == 201, record.text
    assert record.json()["content"] == "沟通顺利，约定下周回访"

    records = await env.client.get(
        f"/api/v1/agents/sales/records?customerId={card['id']}", headers=headers
    )
    assert records.status_code == 200
    assert len(records.json()["items"]) == 1


async def test_internal_data_api_with_service_token(env, create_user):
    user = await create_user("mike")
    token, _ = await env.app.state.auth_service.issue_service_token("test-service")
    headers = {
        "Authorization": f"Bearer {token}",
        "X-User-Id": str(user.id),
        "X-Tenant-Id": str(user.tenant_id),
    }

    created = await env.client.post(
        "/internal/data/customer_card", headers=headers, json={"name": "内部创建"}
    )
    assert created.status_code == 201, created.text
    card_id = created.json()["id"]

    fetched = await env.client.get(f"/internal/data/customer_card/{card_id}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["name"] == "内部创建"

    listed = await env.client.get("/internal/data/customer_card", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["items"][0]["name"] == "内部创建"

    missing_context = await env.client.get(
        "/internal/data/customer_card",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert missing_context.status_code == 400


async def test_internal_search_api(env, create_user):
    user = await create_user("search_user")
    other = await create_user("search_other")
    token, _ = await env.app.state.auth_service.issue_service_token("test-service")
    headers = {
        "Authorization": f"Bearer {token}",
        "X-User-Id": str(user.id),
        "X-Tenant-Id": str(user.tenant_id),
    }
    other_headers = {
        "Authorization": f"Bearer {token}",
        "X-User-Id": str(other.id),
        "X-Tenant-Id": str(other.tenant_id),
    }

    for name, company in (("张三", "某某科技"), ("李四", "另一家公司")):
        created = await env.client.post(
            "/internal/data/customer_card",
            headers=headers,
            json={"name": name, "company": company},
        )
        assert created.status_code == 201, created.text

    by_name = await env.client.post(
        "/internal/data/customer_card/search",
        headers=headers,
        json={"query": "张三"},
    )
    assert by_name.status_code == 200, by_name.text
    assert [item["name"] for item in by_name.json()["items"]] == ["张三"]

    by_company = await env.client.post(
        "/internal/data/customer_card/search",
        headers=headers,
        json={"query": "某某"},
    )
    assert [item["name"] for item in by_company.json()["items"]] == ["张三"]

    no_match = await env.client.post(
        "/internal/data/customer_card/search",
        headers=headers,
        json={"query": "王五"},
    )
    assert no_match.json()["items"] == []

    wildcard = await env.client.post(
        "/internal/data/customer_card/search",
        headers=headers,
        json={"query": "%"},
    )
    assert wildcard.json()["items"] == []

    other_user = await env.client.post(
        "/internal/data/customer_card/search",
        headers=other_headers,
        json={"query": "张三"},
    )
    assert other_user.json()["items"] == []

    unsupported = await env.client.post(
        "/internal/data/agent_task/search",
        headers=headers,
        json={"query": "x"},
    )
    assert unsupported.status_code == 400
    assert unsupported.json()["code"] == "validation_error"


async def test_visit_and_record_reject_other_users_customer(env, create_user, login):
    await create_user("mia")
    await create_user("nina")
    mia_headers = {"Authorization": f"Bearer {(await login('mia'))['accessToken']}"}
    nina_headers = {"Authorization": f"Bearer {(await login('nina'))['accessToken']}"}

    card = (
        await env.client.post(
            "/api/v1/agents/sales/cards", headers=mia_headers, json={"name": "mia-card"}
        )
    ).json()

    visit = await env.client.post(
        "/api/v1/agents/sales/visits",
        headers=nina_headers,
        json={"customerId": card["id"], "plannedAt": "2026-12-09T10:00:00+08:00"},
    )
    assert visit.status_code == 404
    assert visit.json()["code"] == "not_found"

    record = await env.client.post(
        "/api/v1/agents/sales/records",
        headers=nina_headers,
        json={"customerId": card["id"], "content": "越权记录"},
    )
    assert record.status_code == 404
    assert record.json()["code"] == "not_found"

    own_card = (
        await env.client.post(
            "/api/v1/agents/sales/cards", headers=nina_headers, json={"name": "nina-card"}
        )
    ).json()
    mia_visit = (
        await env.client.post(
            "/api/v1/agents/sales/visits",
            headers=mia_headers,
            json={"customerId": card["id"], "plannedAt": "2026-12-09T10:00:00+08:00"},
        )
    ).json()
    foreign_plan = await env.client.post(
        "/api/v1/agents/sales/records",
        headers=nina_headers,
        json={
            "customerId": own_card["id"],
            "planId": mia_visit["id"],
            "content": "借用他人计划",
        },
    )
    assert foreign_plan.status_code == 404
    assert foreign_plan.json()["code"] == "not_found"
