from __future__ import annotations

import json
import logging
import sys

from app.core.logging import JsonFormatter, redact, redact_text


def _payload(record: logging.LogRecord) -> dict:
    return json.loads(JsonFormatter().format(record))


def test_redact_text_masks_credentials() -> None:
    text = redact_text(
        "Authorization: Bearer abcdefgh12345678 password=hunter2 sk-1234567890abcdefgh"
    )
    assert "abcdefgh12345678" not in text
    assert "hunter2" not in text
    assert "sk-1234567890abcdefgh" not in text
    assert "Bearer ***" in text
    assert "password=***" in text
    assert "sk-***" in text


def test_redact_text_keeps_ordinary_words() -> None:
    text = "max_tokens=1024 token_type=access refresh_count=2"
    assert redact_text(text) == text


def test_redact_handles_strings_in_dicts_and_lists() -> None:
    value = redact(
        {
            "password": "hunter2",
            "note": "Bearer abcdefgh12345678",
            "items": ["sk-1234567890abcdefgh"],
        }
    )
    assert value["password"] == "***"
    assert "abcdefgh12345678" not in value["note"]
    assert value["items"][0] == "sk-***"


def test_formatter_redacts_message_and_extra_fields() -> None:
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "login Bearer abcdefgh12345678 password=hunter2",
        None,
        None,
    )
    record.password = "hunter2"

    payload = _payload(record)

    assert "abcdefgh12345678" not in payload["message"]
    assert "hunter2" not in payload["message"]
    assert payload["password"] == "***"


def test_formatter_redacts_exception_text() -> None:
    try:
        raise RuntimeError("access_token=abc123secret")
    except RuntimeError:
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        "test",
        logging.ERROR,
        __file__,
        1,
        "failed",
        None,
        exc_info,
    )
    payload = _payload(record)

    assert "abc123secret" not in payload["exc_info"]
    assert "access_token=***" in payload["exc_info"]
