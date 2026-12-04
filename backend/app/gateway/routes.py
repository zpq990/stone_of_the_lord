"""Gateway HTTP routes (rules first, optional LLM fallback)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from app.auth.deps import get_principal
from app.common.principal import Principal
from app.common.schemas import CamelModel
from app.gateway.multi_intent import detect_multi_intents

router = APIRouter(prefix="/api/v1/gateway", tags=["gateway"])


class RouteRequest(CamelModel):
    input: str = Field(min_length=1, max_length=2000)


class RouteResponse(CamelModel):
    intent: str
    layer: str
    matched: str | None = None
    confidence: float
    intents: list[str] | None = None


@router.post("/route", response_model=RouteResponse)
async def route(
    payload: RouteRequest,
    request: Request,
    _principal: Annotated[Principal, Depends(get_principal)],
) -> RouteResponse:
    decision = await request.app.state.gateway_router.route(payload.input)
    intents = None
    if decision.intent in {"research", "copywriting", "general"}:
        detected = detect_multi_intents(payload.input)
        if len(detected) > 1:
            intents = list(detected)
    return RouteResponse(
        intent=decision.intent,
        layer=decision.layer,
        matched=decision.matched,
        confidence=decision.confidence,
        intents=intents,
    )
