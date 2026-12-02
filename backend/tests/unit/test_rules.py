from __future__ import annotations

from app.gateway.rules import RuleRouter


def _router(tmp_path):
    config = tmp_path / "rules.yaml"
    config.write_text(
        """
rules:
  - intent: sales
    priority: 1
    patterns: ["拜访", "拜访客户"]
  - intent: research
    priority: 2
    patterns: ["调研", "报告"]
  - intent: copywriting
    priority: 1
    patterns: ["文案"]
""",
        encoding="utf-8",
    )
    return RuleRouter.from_yaml(config)


def test_longest_match_wins(tmp_path):
    decision = _router(tmp_path).route("明天去拜访客户")
    assert decision.intent == "sales"
    assert decision.matched == "拜访客户"
    assert decision.layer == "rule"


def test_priority_breaks_ties(tmp_path):
    decision = _router(tmp_path).route("帮我写文案")
    assert decision.intent == "copywriting"


def test_fallback_when_no_match(tmp_path):
    decision = _router(tmp_path).route("今天天气不错")
    assert decision.intent == "general"
    assert decision.layer == "fallback"
    assert decision.confidence == 0.0


def test_missing_file_yields_empty_router(tmp_path):
    router = RuleRouter.from_yaml(tmp_path / "missing.yaml")
    assert router.rules == []
