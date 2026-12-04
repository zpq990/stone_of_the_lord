from __future__ import annotations

import pytest

from app.gateway.multi_intent import detect_multi_intents, split_multi_intent_inputs


@pytest.mark.parametrize(
    "text",
    [
        "调研 AI CRM 趋势并写一条朋友圈文案",
        "分析竞品后生成一篇公众号推文",
        "帮我研究一下市场，再起草一条小红书笔记",
        "帮我写一条小红书种草笔记，顺便调研竞品",
    ],
)
def test_detects_research_and_copy_request(text: str) -> None:
    assert detect_multi_intents(text) == ("research", "copywriting")


@pytest.mark.parametrize(
    "text",
    [
        "帮我调研 AI CRM 趋势",
        "写一条朋友圈文案",
        "写一篇市场分析",
        "写一条市场分析文案",
        "调研小红书文案",
        "分析这段文案的问题",
        "文案我自己写，顺手调研竞品",
        "今天天气不错",
    ],
)
def test_ignores_single_intent_or_ambiguous_input(text: str) -> None:
    assert detect_multi_intents(text) == ()


@pytest.mark.parametrize(
    ("text", "research", "copywriting"),
    [
        (
            "调研 AI CRM 趋势并写一条朋友圈文案",
            "调研 AI CRM 趋势",
            "AI CRM 趋势，写一条朋友圈文案",
        ),
        (
            "分析竞品后生成一篇公众号推文",
            "分析竞品",
            "竞品，生成一篇公众号推文",
        ),
        (
            "帮我研究一下市场，再起草一条小红书笔记",
            "帮我研究一下市场",
            "市场，起草一条小红书笔记",
        ),
        (
            "帮我写一条小红书种草笔记，顺便调研竞品",
            "调研竞品",
            "帮我写一条小红书种草笔记",
        ),
        (
            "AI CRM 趋势，调研一下，再写一条朋友圈文案",
            "AI CRM 趋势，调研一下",
            "AI CRM 趋势，写一条朋友圈文案",
        ),
    ],
)
def test_splits_input_per_intent(text: str, research: str, copywriting: str) -> None:
    assert split_multi_intent_inputs(text) == {
        "research": research,
        "copywriting": copywriting,
    }


@pytest.mark.parametrize(
    "text",
    [
        "写一条关于调研的文案",
        "帮我调研 AI CRM 趋势",
        "写一条朋友圈文案",
        "调研并写一条文案",
        "",
    ],
)
def test_does_not_split_ambiguous_input(text: str) -> None:
    assert split_multi_intent_inputs(text) is None


def test_does_not_prepend_subject_when_copy_exceeds_purpose_limit() -> None:
    copywriting = "写一条" + "面向企业客户" * 9 + "的朋友圈文案"
    result = split_multi_intent_inputs(f"调研 AI CRM 并{copywriting}")

    assert result is not None
    assert result["copywriting"] == copywriting
