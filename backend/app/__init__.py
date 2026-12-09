"""FastAPI application factory."""

from __future__ import annotations

import os

# LangGraph -> langchain-core -> langsmith is a transitive dependency. This
# project is local-first and must not upload traces to the LangSmith cloud,
# even when the host shell exports LANGCHAIN_TRACING_V2/LANGSMITH_API_KEY.
# This module is imported before any app submodule (including the research
# graph), so the flags are set before langchain-core reads them.
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGCHAIN_TRACING"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGSMITH_TRACING_V2"] = "false"
os.environ.pop("LANGSMITH_API_KEY", None)
os.environ.pop("LANGCHAIN_API_KEY", None)
