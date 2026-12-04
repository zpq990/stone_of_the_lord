"""Rule-based detection of inputs that ask for both research and copywriting."""

from __future__ import annotations

import re

# Keep in sync with app.orchestration.aggregate.STREAMABLE_INTENTS. The gateway
# package must not import orchestration, so the tuple lives here as well.
MULTI_INTENTS = ("research", "copywriting")

_CLAUSE_SPLIT = re.compile(r"[，,。；;！!？?\n]+")

_RESEARCH_CUES = (
    "调研",
    "研究",
    "分析",
    "调查",
    "查一下",
    "了解一下",
    "对比",
    "搜集",
    "收集",
    "评估",
    "盘点",
)

_GENERATION_VERBS = (
    "写",
    "撰写",
    "生成",
    "起草",
    "创作",
    "来一条",
    "来一段",
    "做一条",
    "做一段",
    "出一篇",
    "出一段",
)

_COPY_PRODUCTS = (
    "文案",
    "朋友圈",
    "小红书",
    "公众号",
    "推文",
    "标题",
    "种草",
    "广告语",
    "宣传语",
    "笔记",
    "帖子",
    "脚本",
    "slogan",
)


def _has_research_task(text: str) -> bool:
    for clause in _CLAUSE_SPLIT.split(text):
        for cue in _RESEARCH_CUES:
            start = clause.find(cue)
            if start < 0:
                continue
            rest = clause[start + len(cue) :]
            # "市场分析文案" is a copy request; the cue modifies the product.
            if rest.startswith(_COPY_PRODUCTS):
                continue
            return True
    return False


def _has_copy_request(text: str) -> bool:
    for clause in _CLAUSE_SPLIT.split(text):
        verb_positions = [
            position for verb in _GENERATION_VERBS if (position := clause.find(verb)) >= 0
        ]
        if not verb_positions:
            continue
        first_verb = min(verb_positions)
        if any((position := clause.find(product)) > first_verb for product in _COPY_PRODUCTS):
            return True
    return False


def detect_multi_intents(text: str) -> tuple[str, ...]:
    """Return both streamable intents when the input asks for both tasks."""
    lowered = text.lower()
    if _has_research_task(lowered) and _has_copy_request(lowered):
        return MULTI_INTENTS
    return ()
