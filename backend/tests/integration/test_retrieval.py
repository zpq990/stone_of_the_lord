from __future__ import annotations

from uuid import uuid4

from app.embeddings.hash import HashEmbeddingProvider
from app.retrieval.index import VectorIndexService


async def _create_report(env, user, title: str, topic: str, content: str) -> dict:
    return await env.app.state.data_layer.create(
        "research_report",
        user.tenant_id,
        user.id,
        {
            "title": title,
            "topic": topic,
            "summary": content,
            "content_md": content,
            "citations": [],
            "sources": [],
        },
    )


async def _create_orchestration_run(env, user) -> dict:
    customer_id = uuid4()
    return await env.app.state.data_layer.create(
        "orchestration_run",
        user.tenant_id,
        user.id,
        {
            "agent_task_id": uuid4(),
            "kind": "data_video",
            "status": "completed",
            "brief": "重点客户回访口播",
            "input": {"customerCardIds": []},
            "source_snapshot": {
                "customers": [
                    {
                        "id": str(customer_id),
                        "name": "重点客户张三",
                        "company": "星河科技",
                        "title": "采购总监",
                        "visitCount": 1,
                    }
                ],
                "visits": [
                    {
                        "id": str(uuid4()),
                        "customerId": str(customer_id),
                        "visitedAt": "2026-12-01T10:00:00Z",
                        "result": "确认续约",
                        "excerpt": "客户关注交付节奏与售后响应。",
                    }
                ],
                "truncated": False,
            },
            "progress": 100,
        },
    )


def _service_headers(token: str, user) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "X-User-Id": str(user.id),
        "X-Tenant-Id": str(user.tenant_id),
    }


async def test_retrieval_indexes_and_ranks_relevant_documents(env, create_user):
    user = await create_user("retrieval_user")
    token, _ = await env.app.state.auth_service.issue_service_token("test-service")
    headers = _service_headers(token, user)

    ai = await _create_report(
        env, user, "AI Agent 行业趋势", "AI Agent", "多 Agent 协作与可观测性。"
    )
    car = await _create_report(env, user, "新能源汽车市场", "新能源汽车", "电池与充电基础设施。")

    provider = HashEmbeddingProvider(512)
    indexer = VectorIndexService(env.session_factory, provider)
    await indexer.index_record("research_report", user.tenant_id, user.id, ai)
    await indexer.index_record("research_report", user.tenant_id, user.id, car)

    response = await env.client.post(
        "/internal/retrieval/search",
        headers=headers,
        json={"query": "AI Agent 趋势", "topK": 3},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is False
    assert body["results"]
    assert body["results"][0]["entityId"] == ai["id"]
    assert body["results"][0]["source"] in {"vector", "hybrid"}

    vector = await env.client.post(
        "/internal/retrieval/search",
        headers=headers,
        json={"query": "AI Agent 趋势", "topK": 3, "mode": "vector"},
    )
    assert vector.status_code == 200, vector.text
    assert vector.json()["results"][0]["entityId"] == ai["id"]

    keyword = await env.client.post(
        "/internal/retrieval/search",
        headers=headers,
        json={"query": "AI Agent", "topK": 3, "mode": "keyword"},
    )
    assert keyword.status_code == 200, keyword.text
    assert any(item["entityId"] == ai["id"] for item in keyword.json()["results"])

    other = await create_user("retrieval_other")
    other_headers = _service_headers(token, other)
    isolated = await env.client.post(
        "/internal/retrieval/search",
        headers=other_headers,
        json={"query": "AI Agent 趋势", "topK": 3},
    )
    assert isolated.status_code == 200, isolated.text
    assert isolated.json()["results"] == []


async def test_retrieval_rejects_missing_service_context(env):
    response = await env.client.post(
        "/internal/retrieval/search",
        json={"query": "x"},
    )
    assert response.status_code == 401


async def test_retrieval_entity_filter(env, create_user):
    user = await create_user("retrieval_filter")
    token, _ = await env.app.state.auth_service.issue_service_token("test-service")
    headers = _service_headers(token, user)
    report = await _create_report(env, user, "AI Agent 行业趋势", "AI Agent", "多 Agent 协作。")

    provider = HashEmbeddingProvider(512)
    indexer = VectorIndexService(env.session_factory, provider)
    await indexer.index_record("research_report", user.tenant_id, user.id, report)

    response = await env.client.post(
        "/internal/retrieval/search",
        headers=headers,
        json={"query": "AI Agent", "entities": ["copywriting"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["results"] == []


async def test_retrieval_indexes_orchestration_runs(env, create_user):
    user = await create_user("retrieval_orchestration")
    token, _ = await env.app.state.auth_service.issue_service_token("test-service")
    headers = _service_headers(token, user)
    run = await _create_orchestration_run(env, user)

    provider = HashEmbeddingProvider(512)
    indexer = VectorIndexService(env.session_factory, provider)
    await indexer.index_record("orchestration_run", user.tenant_id, user.id, run)

    response = await env.client.post(
        "/internal/retrieval/search",
        headers=headers,
        json={
            "query": "星河科技",
            "entities": ["orchestration_run"],
            "mode": "keyword",
        },
    )
    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert results, response.text
    hit = results[0]
    assert hit["entityType"] == "orchestration_run"
    assert hit["entityId"] == run["id"]
    assert hit["url"] == f"/video/runs/{run['id']}"
    assert "1 位客户" in hit["snippet"] and "1 条拜访记录" in hit["snippet"]

    other = await create_user("retrieval_orchestration_other")
    other_headers = _service_headers(token, other)
    isolated = await env.client.post(
        "/internal/retrieval/search",
        headers=other_headers,
        json={"query": "星河科技", "entities": ["orchestration_run"]},
    )
    assert isolated.status_code == 200, isolated.text
    assert isolated.json()["results"] == []


async def test_gateway_query_includes_orchestration_runs(env, create_user):
    user = await create_user("query_orchestration")
    run = await _create_orchestration_run(env, user)

    provider = HashEmbeddingProvider(512)
    indexer = VectorIndexService(env.session_factory, provider)
    await indexer.index_record("orchestration_run", user.tenant_id, user.id, run)

    login = await env.client.post(
        "/api/v1/auth/login",
        json={"username": "query_orchestration", "password": "password123"},
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['accessToken']}"}

    response = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers=headers,
        json={"input": "星河科技", "intent": "query"},
    )
    assert response.status_code == 200, response.text
    references = response.json()["result"]["references"]
    assert any(
        item["entity"] == "orchestration_run" and item["url"] == f"/video/runs/{run['id']}"
        for item in references
    ), references

    sales_key = await env.client.post(
        "/api/v1/apikeys",
        headers=headers,
        json={"name": "sales-only", "scopes": ["sales:rw"]},
    )
    assert sales_key.status_code == 201, sales_key.text
    sales_response = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers={"X-API-Key": sales_key.json()["plaintext"]},
        json={"input": "星河科技", "intent": "query"},
    )
    assert sales_response.status_code == 200, sales_response.text
    sales_refs = sales_response.json()["result"]["references"]
    assert all(item["entity"] != "orchestration_run" for item in sales_refs), sales_refs
