"""Model registry loaded from config/registry/llm_providers.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.common.errors import ValidationError
from app.llm.base import ModelInfo


@dataclass(frozen=True)
class ModelRegistry:
    models: tuple[ModelInfo, ...]
    default_alias: str
    _by_alias: dict[str, ModelInfo] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_by_alias", {model.alias: model for model in self.models})
        if self.default_alias not in self._by_alias and self.models:
            object.__setattr__(self, "default_alias", self.models[0].alias)

    @classmethod
    def from_yaml(
        cls,
        path: Path,
        *,
        fallback_alias: str,
        fallback_provider: str,
    ) -> ModelRegistry:
        models: list[ModelInfo] = []
        if path.is_file():
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            for provider in raw.get("llm_providers", []):
                provider_type = str(provider.get("type") or provider.get("id") or "opencode")
                for entry in provider.get("models", []):
                    alias = str(entry.get("alias") or entry.get("model"))
                    models.append(
                        ModelInfo(
                            alias=alias,
                            provider=provider_type,
                            model=str(entry.get("model") or alias.removeprefix("llm/")),
                            default_for=tuple(str(item) for item in entry.get("default_for", [])),
                        )
                    )
        if not models:
            models.append(
                ModelInfo(
                    alias=fallback_alias,
                    provider=fallback_provider,
                    model=fallback_alias.removeprefix("llm/"),
                    default_for=("research", "copywriting", "video"),
                )
            )
        aliases = {model.alias for model in models}
        default_alias = fallback_alias
        if default_alias not in aliases:
            candidate = f"llm/{fallback_alias.removeprefix('llm/')}"
            if candidate in aliases:
                default_alias = candidate
            else:
                matched = next(
                    (
                        model.alias
                        for model in models
                        if model.model == fallback_alias
                        or model.model == fallback_alias.removeprefix("llm/")
                    ),
                    None,
                )
                default_alias = matched or models[0].alias
        return cls(models=tuple(models), default_alias=default_alias)

    def resolve(self, alias: str | None) -> ModelInfo:
        if alias is None:
            return self._by_alias[self.default_alias]
        model = self._by_alias.get(alias)
        if model is not None:
            return model
        candidate = f"llm/{alias.removeprefix('llm/')}"
        model = self._by_alias.get(candidate)
        if model is not None:
            return model
        for item in self.models:
            if item.model == alias or item.model == alias.removeprefix("llm/"):
                return item
        raise ValidationError(
            "Unknown model",
            details={"model": alias, "allowed": sorted(self._by_alias)},
        )

    def default_for(self, intent: str) -> ModelInfo:
        for model in self.models:
            if intent in model.default_for:
                return model
        return self.resolve(None)

    def list_models(self) -> list[ModelInfo]:
        return list(self.models)
