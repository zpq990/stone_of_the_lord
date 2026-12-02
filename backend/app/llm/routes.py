"""Model listing endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.auth.deps import get_principal
from app.common.principal import Principal
from app.common.schemas import CamelModel
from app.llm.registry import ModelRegistry

router = APIRouter(prefix="/api/v1", tags=["models"])


class ModelOut(CamelModel):
    id: str
    provider: str
    default_for: list[str]
    default: bool


@router.get("/models", response_model=list[ModelOut])
async def list_models(
    request: Request,
    _principal: Annotated[Principal, Depends(get_principal)],
) -> list[ModelOut]:
    registry: ModelRegistry = request.app.state.model_registry
    return [
        ModelOut(
            id=model.alias,
            provider=model.provider,
            default_for=list(model.default_for),
            default=model.alias == registry.default_alias,
        )
        for model in registry.list_models()
    ]
