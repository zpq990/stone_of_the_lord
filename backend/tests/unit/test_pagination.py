from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.casing import camelize, to_camel, to_snake
from app.common.errors import ValidationError
from app.common.pagination import decode_cursor, encode_cursor


def test_cursor_roundtrip():
    created_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    entity_id = uuid4()
    cursor = encode_cursor(created_at, entity_id)
    decoded_at, decoded_id = decode_cursor(cursor)
    assert decoded_at == created_at
    assert decoded_id == entity_id


def test_cursor_preserves_microseconds_and_order():
    base = datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=UTC)
    first = encode_cursor(base, uuid4())
    second = encode_cursor(base + timedelta(microseconds=1), uuid4())
    assert first != second
    assert decode_cursor(first)[0] < decode_cursor(second)[0]


def test_invalid_cursor_raises_validation_error():
    with pytest.raises(ValidationError):
        decode_cursor("!!!not-a-cursor!!!")


def test_casing_helpers():
    assert to_camel("created_at") == "createdAt"
    assert to_snake("createdAt") == "created_at"
    assert camelize({"next_cursor": None, "items": [{"user_id": 1}]}) == {
        "nextCursor": None,
        "items": [{"userId": 1}],
    }
