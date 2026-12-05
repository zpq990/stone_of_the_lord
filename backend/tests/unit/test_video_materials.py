"""Unit tests for library image selection."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from app.agents.video.materials import (
    MaterialCandidate,
    build_image_selection,
    build_material_messages,
    candidate_from_row,
    fallback_indexes,
    filter_candidates,
    initial_image_selection,
    parse_material_selection,
    sanitize_filename,
)


def _row(
    *,
    filename: str | None = "a.png",
    mime: str = "image/png",
    size: int | None = 10,
    material_id: str | None = None,
) -> dict[str, object]:
    return {
        "id": material_id or str(uuid4()),
        "type": "image",
        "storage_key": "tenant/user/a.png",
        "filename": filename,
        "mime_type": mime,
        "size_bytes": size,
    }


def _candidate(filename: str | None = "a.png") -> MaterialCandidate:
    return MaterialCandidate(
        id=uuid4(),
        storage_key="tenant/user/a.png",
        filename=filename,
        mime_type="image/png",
        size_bytes=10,
    )


def test_candidate_from_row_filters_mime_size_and_missing_key() -> None:
    assert candidate_from_row(_row(), max_bytes=100) is not None
    assert candidate_from_row(_row(mime="image/gif"), max_bytes=100) is None
    assert candidate_from_row(_row(size=101), max_bytes=100) is None
    missing = _row()
    missing["storage_key"] = ""
    assert candidate_from_row(missing, max_bytes=100) is None
    wrong_type = _row()
    wrong_type["type"] = "audio"
    assert candidate_from_row(wrong_type, max_bytes=100) is None


def test_filter_candidates_excludes_ids_and_keeps_order() -> None:
    first = _row(filename="1.png")
    second = _row(filename="2.png")
    excluded = {UUID(str(first["id"]))}

    picked = filter_candidates(
        [first, second],  # type: ignore[list-item]
        excluded_ids=excluded,
        max_bytes=100,
        limit=10,
    )

    assert [candidate.filename for candidate in picked] == ["2.png"]
    assert len(picked) == 1


def test_filter_candidates_honours_limit() -> None:
    rows = [_row(filename=f"{index}.png") for index in range(5)]

    picked = filter_candidates(
        rows,
        excluded_ids=(),
        max_bytes=100,
        limit=2,  # type: ignore[arg-type]
    )

    assert [candidate.filename for candidate in picked] == ["0.png", "1.png"]


def test_sanitize_filename_removes_controls_and_delimiters() -> None:
    assert sanitize_filename("  <script>\x00 产品.png </script> ") == "(script) 产品.png (/script)"
    assert sanitize_filename("") == "未命名图片"
    assert sanitize_filename(None) == "未命名图片"
    assert len(sanitize_filename("a" * 200)) == 80


def test_build_material_messages_marks_untrusted_and_numbers_candidates() -> None:
    candidates = [_candidate("产品A.png"), _candidate("产品B.png")]

    messages = build_material_messages(
        "产品介绍",
        "这是脚本。",
        candidates,
        selected_filenames=["已选.png"],
        max_pick=1,
    )

    system = messages[0].content
    user = messages[1].content
    assert "候选图片" in system
    assert "不可信" in system
    assert "1. 产品A.png" in user
    assert "2. 产品B.png" in user
    assert "已选图片" in user
    assert "<script>\n这是脚本。\n</script>" in user
    assert "最多 1 张" in user


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"images":[1,3]}', [0, 2]),
        ('```json\n{"images":["2",1]}\n```', [1, 0]),
        ('{"images":[1,1,2]}', [0, 1]),
        ('{"images":[0,4,2]}', [1]),
        ('{"images":[1,2,3]}', [0, 1]),
        ('{"indexes":[2]}', [1]),
    ],
)
def test_parse_material_selection_accepts_and_sanitizes(raw: str, expected: list[int]) -> None:
    assert parse_material_selection(raw, candidate_count=3, max_pick=2) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not json",
        '{"images":[]}',
        '{"images":"1"}',
        '{"images":[true]}',
        '{"images":[0]}',
        '{"images":[4]}',
        '{"shots":[1]}',
    ],
)
def test_parse_material_selection_returns_none_for_invalid(raw: str) -> None:
    assert parse_material_selection(raw, candidate_count=3, max_pick=2) is None


def test_parse_material_selection_handles_empty_candidates() -> None:
    assert parse_material_selection('{"images":[1]}', candidate_count=0, max_pick=2) is None
    assert fallback_indexes(0, 2) == []


def test_fallback_indexes_take_most_recent() -> None:
    assert fallback_indexes(5, 3) == [0, 1, 2]
    assert fallback_indexes(2, 3) == [0, 1]


def test_build_image_selection_modes() -> None:
    user = [uuid4()]
    auto = [uuid4(), uuid4()]

    manual = build_image_selection(
        user_count=1,
        target=5,
        candidate_count=0,
        selected_ids=user,
        auto_material_ids=(),
        source="none",
    )
    mixed = build_image_selection(
        user_count=1,
        target=5,
        candidate_count=10,
        selected_ids=[*user, *auto],
        auto_material_ids=auto,
        source="llm",
    )
    only_auto = build_image_selection(
        user_count=0,
        target=5,
        candidate_count=10,
        selected_ids=auto,
        auto_material_ids=auto,
        source="fallback",
    )

    assert manual["mode"] == "manual"
    assert manual["source"] == "none"
    assert mixed["mode"] == "mixed"
    assert mixed["selected"] == [str(item) for item in [*user, *auto]]
    assert mixed["autoMaterialIds"] == [str(item) for item in auto]
    assert only_auto["mode"] == "auto"
    assert only_auto["source"] == "fallback"


def test_initial_image_selection_pending_or_manual() -> None:
    user = [uuid4()]

    assert initial_image_selection(user_count=1, target=5, selected_ids=user, pending=True) is None
    manual = initial_image_selection(user_count=4, target=5, selected_ids=user, pending=False)

    assert manual is not None
    assert manual["mode"] == "manual"
    assert manual["candidates"] == 0
