from __future__ import annotations

import math

from app.embeddings.hash import HashEmbeddingProvider
from app.retrieval.index import build_document


async def test_hash_embedding_dimension_and_similarity() -> None:
    provider = HashEmbeddingProvider(512)
    first, second, third = await provider.embed(
        [
            "AI Agent 行业趋势",
            "AI Agent 趋势",
            "新能源汽车市场",
        ]
    )

    assert len(first) == 512
    assert math.isclose(sum(value * value for value in first) ** 0.5, 1.0, rel_tol=1e-6)

    def cosine(left: list[float], right: list[float]) -> float:
        return sum(a * b for a, b in zip(left, right, strict=True))

    assert cosine(first, second) > cosine(first, third)


def test_build_document_for_research_and_copywriting() -> None:
    research = build_document(
        "research_report",
        {
            "id": "01a2354e-a1d4-72eb-ba9b-d6c10c5de0fb",
            "title": "AI Agent 趋势",
            "topic": "AI Agent",
            "summary": "行业正在进入多 Agent 协作阶段。",
            "content_md": "正文内容",
        },
    )
    assert research is not None
    assert "AI Agent 趋势" in research.text
    assert research.metadata["url"].startswith("/research/")
    assert len(research.content_hash) == 64

    copywriting = build_document(
        "copywriting",
        {
            "id": "01a2354e-a1d4-72eb-ba9b-d6c10c5de0fb",
            "purpose": "朋友圈推广",
            "style": "轻松",
            "audience": "老客户",
            "content_md": "文案正文",
        },
    )
    assert copywriting is not None
    assert "朋友圈推广" in copywriting.text
    assert copywriting.metadata["url"].startswith("/copywriting/")

    assert build_document("agent_task", {"id": "x"}) is None
