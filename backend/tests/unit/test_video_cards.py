"""Unit tests for Pillow data-card planning and rendering."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from PIL import Image

from app.agents.video.cards import (
    CoverCard,
    CustomerCard,
    SummaryCard,
    build_card_plan,
    build_card_plan_payload,
    resolve_font_path,
    write_cards,
)
from app.agents.video.renderer import VideoRenderError

SNAPSHOT = {
    "customers": [
        {
            "id": "11111111-1111-1111-1111-111111111111",
            "name": "张三",
            "company": "甲公司",
            "title": "采购总监",
            "tags": ["VIP", "老客户"],
            "visitCount": 2,
        },
        {
            "id": "22222222-2222-2222-2222-222222222222",
            "name": "李四",
            "company": "乙公司",
            "title": "经理",
            "tags": [],
            "visitCount": 1,
        },
        {
            "id": "33333333-3333-3333-3333-333333333333",
            "name": "王五",
            "company": None,
            "title": None,
            "tags": ["新客户"],
            "visitCount": 0,
        },
    ],
    "visits": [
        {
            "id": "v1",
            "customerId": "11111111-1111-1111-1111-111111111111",
            "visitedAt": "2026-12-05T10:00:00+00:00",
            "result": "有意向",
            "excerpt": "确认下周续约，对价格还有一点顾虑。",
        },
        {
            "id": "v2",
            "customerId": "11111111-1111-1111-1111-111111111111",
            "visitedAt": "2026-12-01T10:00:00+00:00",
            "result": "待跟进",
            "excerpt": "介绍了新品。",
        },
        {
            "id": "v3",
            "customerId": "22222222-2222-2222-2222-222222222222",
            "visitedAt": "2026-12-03T10:00:00+00:00",
            "result": "有意向",
            "excerpt": "沟通顺利。",
        },
    ],
    "truncated": False,
}

TODAY = date(2026, 12, 7)


def test_build_card_plan_cover_customers_summary() -> None:
    plan = build_card_plan(SNAPSHOT, brief="12 月客户回访回顾", max_cards=10, today=TODAY)
    assert [type(slide) for slide in plan.slides] == [
        CoverCard,
        CustomerCard,
        CustomerCard,
        CustomerCard,
        SummaryCard,
    ]
    cover = plan.slides[0]
    assert isinstance(cover, CoverCard)
    assert cover.heading == "12 月客户回访回顾"
    assert cover.customer_count == 3
    assert cover.visit_count == 3
    assert cover.date_text == "2026 年 12 月 7 日"

    first = plan.slides[1]
    assert isinstance(first, CustomerCard)
    assert first.name == "张三"
    assert first.company == "甲公司"
    assert first.role == "采购总监"
    assert first.tags == ("VIP", "老客户")
    assert first.visit_count == 2
    assert first.last_visit == "2026-12-05"
    assert first.last_result == "有意向"
    assert first.last_excerpt == "确认下周续约，对价格还有一点顾虑。"

    last = plan.slides[2]
    assert isinstance(last, CustomerCard)
    assert last.last_visit == "2026-12-03"

    summary = plan.slides[4]
    assert isinstance(summary, SummaryCard)
    assert summary.customer_count == 3
    assert summary.visit_count == 3
    assert summary.results == (("有意向", 2), ("待跟进", 1))


def test_build_card_plan_truncates_customers_and_marks_summary() -> None:
    plan = build_card_plan(SNAPSHOT, brief="回访", max_cards=4, today=TODAY)
    assert len(plan.slides) == 4
    assert plan.truncated is True
    assert [slide.name for slide in plan.slides if isinstance(slide, CustomerCard)] == [
        "张三",
        "李四",
    ]
    summary = plan.slides[-1]
    assert isinstance(summary, SummaryCard)
    # Summary still covers every selected customer and visit.
    assert summary.customer_count == 3
    assert summary.visit_count == 3


def test_build_card_plan_minimum_sizes() -> None:
    cover_only = build_card_plan(SNAPSHOT, brief="回访", max_cards=1, today=TODAY)
    assert len(cover_only.slides) == 1
    assert isinstance(cover_only.slides[0], CoverCard)

    cover_and_summary = build_card_plan(SNAPSHOT, brief="回访", max_cards=2, today=TODAY)
    assert [type(slide) for slide in cover_and_summary.slides] == [CoverCard, SummaryCard]

    empty = build_card_plan(SNAPSHOT, brief="回访", max_cards=0, today=TODAY)
    assert empty.slides == ()


def test_build_card_plan_breaks_down_more_than_four_results() -> None:
    snapshot = {
        "customers": SNAPSHOT["customers"][:1],
        "visits": [
            {"customerId": SNAPSHOT["customers"][0]["id"], "result": "有意向"},
            {"customerId": SNAPSHOT["customers"][0]["id"], "result": "有意向"},
            {"customerId": SNAPSHOT["customers"][0]["id"], "result": "待跟进"},
            {"customerId": SNAPSHOT["customers"][0]["id"], "result": "拒绝"},
            {"customerId": SNAPSHOT["customers"][0]["id"], "result": "已签约"},
            {"customerId": SNAPSHOT["customers"][0]["id"], "result": "其他结果"},
        ],
    }
    plan = build_card_plan(snapshot, brief="回访", max_cards=10, today=TODAY)
    summary = plan.slides[-1]
    assert isinstance(summary, SummaryCard)
    assert len(summary.results) == 5
    assert summary.results[-1] == ("其他", 1)


def test_build_card_plan_payload() -> None:
    plan = build_card_plan(SNAPSHOT, brief="回访", max_cards=4, today=TODAY)
    payload = build_card_plan_payload(plan, width=1080, height=1920)
    assert payload["source"] == "pillow"
    assert payload["truncated"] is True
    assert payload["width"] == 1080
    assert payload["height"] == 1920
    cards = payload["cards"]
    assert [card["kind"] for card in cards] == ["cover", "customer", "customer", "summary"]
    assert cards[1]["customerId"] == SNAPSHOT["customers"][0]["id"]
    assert cards[1]["visitCount"] == 2


def test_resolve_font_path_rejects_missing_explicit_path(tmp_path: Path) -> None:
    missing = tmp_path / "missing.ttf"
    with pytest.raises(VideoRenderError) as caught:
        resolve_font_path(missing)
    assert caught.value.code == "video_card_font_missing"


def test_write_cards_renders_png_files(tmp_path: Path) -> None:
    try:
        font = resolve_font_path()
    except VideoRenderError:
        pytest.skip("no CJK font available on this machine")
    plan = build_card_plan(SNAPSHOT, brief="12 月客户回访回顾", max_cards=10, today=TODAY)
    paths = write_cards(
        plan.slides,
        tmp_path,
        width=360,
        height=640,
        font_path=font,
    )
    assert len(paths) == len(plan.slides)
    for path in paths:
        assert path.is_file()
        assert path.stat().st_size > 1024
        with Image.open(path) as image:
            assert image.size == (360, 640)
            assert image.format == "PNG"
