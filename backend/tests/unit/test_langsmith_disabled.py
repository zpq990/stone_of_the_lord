"""The local app must never enable LangSmith cloud tracing."""

from __future__ import annotations

import os

import app  # noqa: F401  # importing the package runs the tracing guard


def test_langsmith_tracing_is_forced_off() -> None:
    assert os.environ["LANGCHAIN_TRACING_V2"] == "false"
    assert os.environ["LANGCHAIN_TRACING"] == "false"
    assert os.environ["LANGSMITH_TRACING"] == "false"
    assert os.environ["LANGSMITH_TRACING_V2"] == "false"
    assert "LANGSMITH_API_KEY" not in os.environ
    assert "LANGCHAIN_API_KEY" not in os.environ
