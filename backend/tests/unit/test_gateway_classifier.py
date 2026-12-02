from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence

from app.gateway.classifier import Classification, LLMGatewayClassifier
from app.gateway.rules import GatewayRouter, RoutingRule, RuleRouter
from app.llm.base import ChatMessage, ModelInfo
from app.llm.registry import ModelRegistry


class FakeLLM:
    def __init__(
        self,
        chunks: Sequence[str] = (),
        *,
        error: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self.chunks = chunks
        self.error = error
        self.delay = delay

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: ModelInfo,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        if self.error is not None:
            raise self.error
        for chunk in self.chunks:
            if self.delay:
                await asyncio.sleep(self.delay)
            yield chunk


def _registry() -> ModelRegistry:
    return ModelRegistry(
        models=(ModelInfo(alias="llm/test", provider="mock", model="test"),),
        default_alias="llm/test",
    )


def _classifier(llm: FakeLLM, timeout: float = 1.0) -> LLMGatewayClassifier:
    return LLMGatewayClassifier(
        llm_client=llm,
        registry=_registry(),
        timeout_seconds=timeout,
        max_tokens=1024,
    )


def _rules() -> RuleRouter:
    return RuleRouter([RoutingRule(intent="sales", priority=1, patterns=("拜访",))])


class FakeClassifier:
    def __init__(self, result: Classification | None) -> None:
        self.result = result
        self.calls: list[str] = []

    async def classify(self, text: str) -> Classification | None:
        self.calls.append(text)
        return self.result


async def test_classifier_parses_json() -> None:
    classifier = _classifier(FakeLLM(['{"intent": "research", "confidence": 0.9}']))
    result = await classifier.classify("看看行业趋势")
    assert result == Classification(intent="research", confidence=0.9)


async def test_classifier_parses_last_json_object() -> None:
    classifier = _classifier(
        FakeLLM(
            [
                "thinking... maybe {not json} ",
                '{"intent": "copywriting", "confidence": 0.8} trailing',
            ]
        )
    )
    result = await classifier.classify("写个文案")
    assert result == Classification(intent="copywriting", confidence=0.8)


async def test_classifier_rejects_invalid_payload() -> None:
    assert await _classifier(FakeLLM(["not json"])).classify("x") is None
    assert (
        await _classifier(FakeLLM(['{"intent": "unknown", "confidence": 0.9}'])).classify("x")
        is None
    )
    assert (
        await _classifier(FakeLLM(['{"intent": "sales", "confidence": 2}'])).classify("x") is None
    )


async def test_classifier_returns_none_on_error() -> None:
    classifier = _classifier(FakeLLM(error=RuntimeError("upstream")))
    assert await classifier.classify("x") is None


async def test_classifier_returns_none_on_timeout() -> None:
    classifier = _classifier(FakeLLM(["slow"], delay=0.05), timeout=0.01)
    assert await classifier.classify("x") is None


async def test_router_rule_hit_skips_classifier() -> None:
    classifier = FakeClassifier(Classification(intent="research", confidence=0.9))
    router = GatewayRouter(_rules(), classifier=classifier)

    decision = await router.route("明天去拜访客户")

    assert decision.intent == "sales"
    assert decision.layer == "rule"
    assert classifier.calls == []


async def test_router_uses_high_confidence_llm_result() -> None:
    classifier = FakeClassifier(Classification(intent="research", confidence=0.9))
    router = GatewayRouter(_rules(), classifier=classifier, confidence_threshold=0.6)

    decision = await router.route("看看行业趋势")

    assert decision.intent == "research"
    assert decision.layer == "llm"
    assert decision.confidence == 0.9
    assert classifier.calls == ["看看行业趋势"]


async def test_router_low_confidence_falls_back() -> None:
    classifier = FakeClassifier(Classification(intent="research", confidence=0.2))
    router = GatewayRouter(_rules(), classifier=classifier, confidence_threshold=0.6)

    decision = await router.route("随便说说")

    assert decision.intent == "general"
    assert decision.layer == "fallback"
    assert decision.confidence == 0.2


async def test_router_without_classifier_falls_back() -> None:
    router = GatewayRouter(_rules(), classifier=None)
    decision = await router.route("随便说说")
    assert decision.intent == "general"
    assert decision.layer == "fallback"
