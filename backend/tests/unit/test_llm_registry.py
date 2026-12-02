from __future__ import annotations

from pathlib import Path

import pytest

from app.common.errors import ValidationError
from app.llm.registry import ModelRegistry

PROJECT_ROOT = Path(__file__).resolve().parents[3]
REGISTRY_PATH = PROJECT_ROOT / "config" / "registry" / "llm_providers.yaml"


def test_registry_loads_models():
    registry = ModelRegistry.from_yaml(
        REGISTRY_PATH, fallback_alias="llm/fallback", fallback_provider="opencode"
    )
    aliases = {model.alias for model in registry.list_models()}
    assert "llm/deepseek-v4-pro" in aliases
    assert registry.resolve("llm/deepseek-v4-pro").model == "deepseek-v4-pro"


def test_default_for_intent():
    registry = ModelRegistry.from_yaml(
        REGISTRY_PATH, fallback_alias="llm/fallback", fallback_provider="opencode"
    )
    assert registry.default_for("research").alias == "llm/deepseek-v4-pro"
    assert registry.default_for("copywriting").alias == "llm/deepseek-v4-pro"


def test_unknown_model_rejected():
    registry = ModelRegistry.from_yaml(
        REGISTRY_PATH, fallback_alias="llm/fallback", fallback_provider="opencode"
    )
    with pytest.raises(ValidationError):
        registry.resolve("llm/not-exist")


def test_actual_model_id_resolves_to_alias():
    registry = ModelRegistry.from_yaml(
        REGISTRY_PATH, fallback_alias="llm/fallback", fallback_provider="opencode"
    )
    assert registry.resolve("deepseek-v4-pro").alias == "llm/deepseek-v4-pro"


def test_default_model_env_accepts_actual_id():
    registry = ModelRegistry.from_yaml(
        REGISTRY_PATH,
        fallback_alias="deepseek-v4-pro",
        fallback_provider="opencode",
    )
    assert registry.default_alias == "llm/deepseek-v4-pro"
    assert registry.resolve(None).model == "deepseek-v4-pro"


def test_missing_file_uses_fallback(tmp_path):
    registry = ModelRegistry.from_yaml(
        tmp_path / "missing.yaml",
        fallback_alias="llm/deepseek-v4-pro",
        fallback_provider="opencode",
    )
    assert registry.resolve(None).alias == "llm/deepseek-v4-pro"
