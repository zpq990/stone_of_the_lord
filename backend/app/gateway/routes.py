"""Gateway HTTP routes (rules first, optional LLM fallback)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from app.auth.deps import get_principal
from app.common.principal import Principal
from app.common.schemas import CamelModel

router = APIRouter(prefix="/api/v1/gateway", tags=["gateway"])


class RouteRequest(CamelModel):
    input: str = Field(min_length=1, max_length=2000)


class RouteResponse(CamelModel):
    intent: str
    layer: str
    matched: str | None = None
    confidence: float


@router.post("/route", response_model=RouteResponse)
async def route(
    payload: RouteRequest,
    request: Request,
    _principal: Annotated[Principal, Depends(get_principal)],
) -> RouteResponse:
    decision = await request.app.state.gateway_router.route(payload.input)
    return RouteResponse(
        intent=decision.intent,
        layer=decision.layer,
        matched=decision.matched,
        confidence=decision.confidence,
    )
