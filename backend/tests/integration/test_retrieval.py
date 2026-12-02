from __future__ import annotations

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
