"""Rule-based detection and splitting for research + copywriting inputs."""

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

_ACTION = (
    "(?:"
    + "|".join(
        re.escape(item)
        for item in sorted(
            {*_GENERATION_VERBS, *_RESEARCH_CUES},
            key=len,
            reverse=True,
        )
    )
    + ")"
)
_OPTIONAL_LEAD = r"(?:帮我|帮忙|请|再|先)?"
_CLAUSE_SPLIT_ALL = re.compile(
    r"[，,。；;！!？?\n]+|"
    r"并且|然后|同时|顺便|以及|接着|随后|"
    rf"之后(?=\s*{_OPTIONAL_LEAD}\s*{_ACTION})|"
    rf"以后(?=\s*{_OPTIONAL_LEAD}\s*{_ACTION})|"
    rf"(?<![最然之以随])后(?=\s*{_OPTIONAL_LEAD}\s*{_ACTION})|"
    rf"再(?=\s*{_OPTIONAL_LEAD}\s*{_ACTION})|"
    rf"并(?=\s*{_OPTIONAL_LEAD}\s*{_ACTION})"
)

_SUBJECT_PREFIXES = ("一下", "关于", "针对", "有关", "对于", "对")


def _clause_has_research(clause: str) -> bool:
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


def _clause_has_copy(clause: str) -> bool:
    verb_positions = [
        position for verb in _GENERATION_VERBS if (position := clause.find(verb)) >= 0
    ]
    if not verb_positions:
        return False
    first_verb = min(verb_positions)
    return any((position := clause.find(product)) > first_verb for product in _COPY_PRODUCTS)


def _has_research_task(text: str) -> bool:
    return any(_clause_has_research(clause) for clause in _CLAUSE_SPLIT.split(text))


def _has_copy_request(text: str) -> bool:
    return any(_clause_has_copy(clause) for clause in _CLAUSE_SPLIT.split(text))


def _research_subject(clause: str) -> str | None:
    for cue in _RESEARCH_CUES:
        start = clause.find(cue)
        if start < 0:
            continue
        rest = clause[start + len(cue) :].strip(" ，,。；;：:、")
        changed = True
        while changed:
            changed = False
            for prefix in _SUBJECT_PREFIXES:
                if rest.startswith(prefix):
                    rest = rest[len(prefix) :].strip(" ，,。；;：:、")
                    changed = True
        if 2 <= len(rest) <= 40 and not rest.lower().startswith(_COPY_PRODUCTS):
            return rest
    return None


def _split_clauses(text: str) -> list[str]:
    clauses: list[str] = []
    for raw in _CLAUSE_SPLIT_ALL.split(text):
        clause = raw.strip(" ，,。；;：:、")
        if clause:
            clauses.append(clause)
    return clauses


def detect_multi_intents(text: str) -> tuple[str, ...]:
    """Return both streamable intents when the input asks for both tasks."""
    lowered = text.lower()
    if _has_research_task(lowered) and _has_copy_request(lowered):
        return MULTI_INTENTS
    return ()


def split_multi_intent_inputs(text: str) -> dict[str, str] | None:
    """Split one mixed input into per-intent inputs when unambiguous."""
    clauses = _split_clauses(text)
    if len(clauses) < 2:
        return None

    flags = [
        (_clause_has_research(clause.lower()), _clause_has_copy(clause.lower()))
        for clause in clauses
    ]
    if any(research and copy for research, copy in flags):
        return None
    if not any(research for research, _ in flags) or not any(copy for _, copy in flags):
        return None

    research_input = "，".join(
        clause
        for clause, (research, copy) in zip(clauses, flags, strict=True)
        if research or not (research or copy)
    )
    copy_input = "，".join(
        clause
        for clause, (research, copy) in zip(clauses, flags, strict=True)
        if copy or not (research or copy)
    )
    if len(research_input) < 4 or len(copy_input) < 4:
        return None

    first_research = next(index for index, (research, _) in enumerate(flags) if research)
    first_copy = next(index for index, (_, copy) in enumerate(flags) if copy)
    if first_research < first_copy:
        subject = _research_subject(clauses[first_research])
        if subject and subject not in copy_input and len(subject) + len(copy_input) + 1 <= 64:
            copy_input = f"{subject}，{copy_input}"

    return {"research": research_input, "copywriting": copy_input}
