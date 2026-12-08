from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any
from uuid import uuid4

import pytest

from app.agents.research.graph import DeepResearchGraph, parse_queries
from app.common import metrics
from app.common.json_extract import extract_json_object
from app.core.config import Settings
from app.llm.base import ChatMessage, ModelInfo
from app.tools.search.base import SearchResult
from app.tools.search.tool import SearchArgs, SearchOutcome, SearchScope

MODEL = ModelInfo(alias="llm/test", provider="mock", model="test")


class ScriptedLLM:
    def __init__(self, responses: Sequence[str]) -> None:
        self._responses = list(responses)
        self.calls = 0

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        del messages, model, temperature, max_tokens
        text = self._responses[min(self.calls, len(self._responses) - 1)] if self._responses else ""
        self.calls += 1
        for index in range(0, len(text), 5):
            yield text[index : index + 5]


class FakeSearch:
    name = "fake_search"
    description = "fake search for graph tests"
    args_schema = SearchArgs

    def __init__(self, outcomes: dict[str, SearchOutcome | Exception]) -> None:
        self._outcomes = outcomes
        self.queries: list[str] = []

    async def ainvoke(self, args: SearchArgs, *, scope: SearchScope) -> SearchOutcome:
        del scope
        self.queries.append(args.query)
        value = self._outcomes.get(args.query)
        if isinstance(value, Exception):
            raise value
        if value is None:
            return SearchOutcome(results=())
        return value


def _settings(**overrides: Any) -> Settings:
    return Settings().model_copy(
        update={
            "research_deep_max_queries": 3,
            "research_deep_max_rounds": 2,
            "research_deep_max_results": 5,
            "research_deep_llm_max_tokens": 128,
            "research_deep_timeout_seconds": 5.0,
            **overrides,
        }
    )


def _scope() -> SearchScope:
    return SearchScope(tenant_id=uuid4(), user_id=uuid4())


def _result(index: int, *, url: str | None = None) -> SearchResult:
    return SearchResult(
        title=f"Result {index}",
        url=url if url is not None else f"https://example.com/{index}",
        snippet=f"snippet {index}",
    )


async def test_graph_plans_parallel_searches_and_reflects() -> None:
    llm = ScriptedLLM(
        [
            '{"queries": ["q1", "q2"]}',
            '{"queries": ["q2", "q3"]}',
            '{"queries": ["q3"]}',
        ]
    )
    search = FakeSearch(
        {
            "q1": SearchOutcome(results=(_result(1), _result(2)), cache_hit=False),
            "q2": SearchOutcome(results=(_result(2), _result(3)), cache_hit=True),
            "q3": SearchOutcome(results=(_result(3), _result(4)), cache_hit=True),
        }
    )
    graph = DeepResearchGraph(settings=_settings(), search=search, llm=llm)
    plan_queries = (
        metrics.REGISTRY.get_sample_value("stone_research_deep_queries_total", {"phase": "plan"})
        or 0.0
    )
    reflect_queries = (
        metrics.REGISTRY.get_sample_value("stone_research_deep_queries_total", {"phase": "reflect"})
        or 0.0
    )

    outcome = await graph.collect("topic", scope=_scope(), model=MODEL)

    assert search.queries == ["q1", "q2", "q3"]
    assert [result.url for result in outcome.results] == [
        "https://example.com/1",
        "https://example.com/2",
        "https://example.com/3",
        "https://example.com/4",
    ]
    assert outcome.rounds == 2
    assert outcome.degraded is False
    assert outcome.cache_hit is False
    assert (
        metrics.REGISTRY.get_sample_value("stone_research_deep_queries_total", {"phase": "plan"})
        == plan_queries + 2
    )
    assert (
        metrics.REGISTRY.get_sample_value("stone_research_deep_queries_total", {"phase": "reflect"})
        == reflect_queries + 1
    )


async def test_invalid_plan_falls_back_to_topic() -> None:
    llm = ScriptedLLM(["not json", "still not json"])
    search = FakeSearch({"topic": SearchOutcome(results=(_result(1),), cache_hit=True)})
    graph = DeepResearchGraph(settings=_settings(), search=search, llm=llm)

    outcome = await graph.collect("topic", scope=_scope(), model=MODEL)

    assert search.queries == ["topic"]
    assert outcome.rounds == 1
    assert outcome.degraded is False
    assert outcome.cache_hit is True


async def test_invalid_reflection_stops_after_one_round() -> None:
    llm = ScriptedLLM(['{"queries": ["q1"]}', "garbage"])
    search = FakeSearch({"q1": SearchOutcome(results=(_result(1),), cache_hit=True)})
    graph = DeepResearchGraph(settings=_settings(), search=search, llm=llm)

    outcome = await graph.collect("topic", scope=_scope(), model=MODEL)

    assert search.queries == ["q1"]
    assert outcome.rounds == 1
    assert len(outcome.results) == 1


async def test_all_searches_failing_marks_degraded_and_skips_reflection() -> None:
    llm = ScriptedLLM(['{"queries": ["q1", "q2"]}'])
    search = FakeSearch(
        {
            "q1": RuntimeError("boom"),
            "q2": RuntimeError("boom"),
        }
    )
    graph = DeepResearchGraph(settings=_settings(), search=search, llm=llm)

    outcome = await graph.collect("topic", scope=_scope(), model=MODEL)

    assert outcome.results == ()
    assert outcome.degraded is True
    assert outcome.cache_hit is False
    assert outcome.rounds == 1
    assert llm.calls == 1


async def test_partial_search_failure_still_returns_evidence() -> None:
    llm = ScriptedLLM(['{"queries": ["q1", "q2"]}', ""])
    search = FakeSearch(
        {
            "q1": RuntimeError("boom"),
            "q2": SearchOutcome(results=(_result(1),), cache_hit=True),
        }
    )
    graph = DeepResearchGraph(settings=_settings(), search=search, llm=llm)

    outcome = await graph.collect("topic", scope=_scope(), model=MODEL)

    assert [result.url for result in outcome.results] == ["https://example.com/1"]
    assert outcome.degraded is True
    assert outcome.cache_hit is False
    assert outcome.rounds == 1


async def test_results_are_deduped_and_capped() -> None:
    llm = ScriptedLLM(['{"queries": ["q1", "q2", "q3", "q4"]}'])
    search = FakeSearch(
        {
            "q1": SearchOutcome(
                results=(_result(1), _result(2), _result(2), _result(9, url="")),
                cache_hit=True,
            ),
            "q2": SearchOutcome(results=(_result(2), _result(3)), cache_hit=True),
        }
    )
    graph = DeepResearchGraph(
        settings=_settings(research_deep_max_queries=2, research_deep_max_results=2),
        search=search,
        llm=llm,
    )

    outcome = await graph.collect("topic", scope=_scope(), model=MODEL)

    assert search.queries == ["q1", "q2"]
    assert [result.url for result in outcome.results] == [
        "https://example.com/1",
        "https://example.com/2",
    ]
    assert outcome.cache_hit is True
    assert outcome.rounds == 1
    assert llm.calls == 1


async def test_cache_hit_requires_every_query_to_hit() -> None:
    llm = ScriptedLLM(['{"queries": ["q1", "q2"]}', ""])
    search = FakeSearch(
        {
            "q1": SearchOutcome(results=(_result(1),), cache_hit=True),
            "q2": SearchOutcome(results=(_result(2),), cache_hit=False),
        }
    )
    graph = DeepResearchGraph(settings=_settings(), search=search, llm=llm)

    outcome = await graph.collect("topic", scope=_scope(), model=MODEL)

    assert len(outcome.results) == 2
    assert outcome.cache_hit is False


@pytest.mark.parametrize(
    ("raw", "max_queries", "expected"),
    [
        ('{"queries": ["a", "A", " b ", "", "c"]}', 2, ["a", "b"]),
        ('```json\n{"queries": ["x", "y"]}\n```', 4, ["x", "y"]),
        ('{"query": "x"}', 4, []),
        ('{"queries": "x"}', 4, []),
        ("not json", 4, []),
        ('{"queries": [1, "ok", null]}', 4, ["ok"]),
        ('{"queries": ["' + "x" * 300 + '"]}', 4, ["x" * 200]),
    ],
)
def test_parse_queries(raw: str, max_queries: int, expected: list[str]) -> None:
    assert parse_queries(raw, max_queries=max_queries) == expected


def test_extract_json_object_handles_fences_and_prose() -> None:
    assert extract_json_object('{"a": 1}') == {"a": 1}
    assert extract_json_object('prefix ```json\n{"a": 1}\n``` suffix') == {"a": 1}
    assert extract_json_object('说明 {"a": 1} 结尾') == {"a": 1}
    assert extract_json_object("[1, 2]") is None
    assert extract_json_object("garbage") is None
