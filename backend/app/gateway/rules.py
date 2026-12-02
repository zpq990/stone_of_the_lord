"""Rule-based intent routing (M0; LLM fallback arrives in M1)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

INTENTS = {"sales", "research", "copywriting", "video", "query", "general"}


@dataclass(frozen=True)
class RoutingRule:
    intent: str
    priority: int
    patterns: tuple[str, ...]


@dataclass(frozen=True)
class RouteDecision:
    intent: str
    layer: str
    matched: str | None
    confidence: float


class RuleRouter:
    def __init__(self, rules: list[RoutingRule]) -> None:
        self.rules = rules

    @classmethod
    def from_yaml(cls, path: Path) -> RuleRouter:
        if not path.is_file():
            return cls([])
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        rules: list[RoutingRule] = []
        for entry in raw.get("rules", []):
            intent = str(entry["intent"])
            if intent not in INTENTS:
                continue
            rules.append(
                RoutingRule(
                    intent=intent,
                    priority=int(entry.get("priority", 100)),
                    patterns=tuple(str(p) for p in entry.get("patterns", [])),
                )
            )
        return cls(rules)

    def route(self, text: str) -> RouteDecision:
        lowered = text.lower()
        best: tuple[int, int, int, str, str] | None = None
        # (pattern length, -priority, rule index, intent, pattern)
        for index, rule in enumerate(self.rules):
            for pattern in rule.patterns:
                if pattern and pattern.lower() in lowered:
                    candidate = (len(pattern), -rule.priority, -index, rule.intent, pattern)
                    if best is None or candidate[:3] > best[:3]:
                        best = candidate
        if best is None:
            return RouteDecision(intent="general", layer="fallback", matched=None, confidence=0.0)
        return RouteDecision(
            intent=best[3],
            layer="rule",
            matched=best[4],
            confidence=1.0,
        )


class GatewayRouter:
    """Two-level router placeholder; only rules are active in M0."""

    def __init__(self, rule_router: RuleRouter) -> None:
        self.rule_router = rule_router

    def route(self, text: str) -> RouteDecision:
        return self.rule_router.route(text)
