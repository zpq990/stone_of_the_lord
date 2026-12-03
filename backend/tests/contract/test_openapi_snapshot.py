from __future__ import annotations

import json

from scripts.export_openapi import CONTRACT_PATH, build_openapi


def test_openapi_matches_snapshot():
    assert CONTRACT_PATH.is_file(), "run: uv run python -m scripts.export_openapi"
    snapshot = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    current = json.loads(json.dumps(build_openapi(), sort_keys=True))
    assert current == snapshot, "OpenAPI changed; regenerate contracts/openapi.json"


def test_key_paths_documented():
    schema = build_openapi()
    paths = schema["paths"]
    assert "/api/v1/auth/login" in paths
    assert "/api/v1/agents/sales/cards" in paths
    assert "/api/v1/files/{material_id}" in paths
    assert "/api/v1/stream/{task_id}" in paths
    assert "/api/v1/agents/video/jobs" in paths
    assert "/api/v1/agents/video/jobs/{job_id}" in paths
    assert "/api/v1/agents/orchestration/runs" in paths
    assert "/api/v1/agents/orchestration/runs/{run_id}" in paths
    assert "/internal/data/{entity}" in paths
    assert "/internal/data/{entity}/search" in paths
    assert "/internal/retrieval/search" in paths
