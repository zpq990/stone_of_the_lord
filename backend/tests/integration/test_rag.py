from __future__ import annotations

import json
from uuid import UUID

from app.embeddings.hash import HashEmbeddingProvider
from app.retrieval.index import VectorIndexService


def parse_sse(text: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    event = None
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and event:
            frames.append((event, json.loads(line.split(":", 1)[1].strip())))
    return frames


async def _generate_research(env, headers, topic: str) -> str:
    response = await env.client.post(
        "/api/v1/agents/research",
        headers=headers,
        json={"topic": topic},
    )
    assert response.status_code == 200, response.text
    frames = parse_sse(response.text)
    assert frames[-1][0] == "done"
    return str(frames[-1][1]["result_id"])


async def _index_research(env, user, report_id: str) -> None:
    record = await env.app.state.data_layer.get(
        "research_report",
        UUID(report_id),
        user.tenant_id,
        user.id,
    )
    provider = HashEmbeddingProvider(512)
    indexer = VectorIndexService(env.session_factory, provider)
    await indexer.index_record("research_report", user.tenant_id, user.id, record)


async def test_research_generation_uses_history_references(env, create_user, login):
    user = await create_user("rag_user")
    token = (await login("rag_user"))["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}

    first_id = await _generate_research(env, headers, "AI Agent 行业趋势")
    await _index_research(env, user, first_id)

    second_id = await _generate_research(env, headers, "AI Agent 趋势")

    detail = await env.client.get(f"/api/v1/agents/research/{second_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()

    history_sources = [item for item in body["sources"] if item.get("source") == "history"]
    assert history_sources, body["sources"]
    assert history_sources[0]["url"] == f"/research/{first_id}"
    assert history_sources[0]["entity"] == "research_report"

    history_citations = [item for item in body["citations"] if item.get("source") == "history"]
    assert history_citations
    assert history_citations[0]["url"] == f"/research/{first_id}"
