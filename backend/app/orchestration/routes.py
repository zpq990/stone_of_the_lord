"""Gateway dispatch route (single intent, sync/stream/async)."""

from __future__ import annotations

import logging
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.auth.deps import get_principal
from app.common.audit import write_audit
from app.common.errors import ServiceUnavailable, get_trace_id
from app.common.principal import Principal
from app.common.sse import sse_response
from app.db.uow import UowFactory
from app.orchestration.pipeline import DispatchOutcome, GatewayPipeline
from app.orchestration.schemas import DispatchRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/gateway", tags=["gateway"])


def get_pipeline(request: Request) -> GatewayPipeline:
    pipeline = getattr(request.app.state, "gateway_pipeline", None)
    if pipeline is None:
        raise ServiceUnavailable("Gateway pipeline is not configured")
    return cast(GatewayPipeline, pipeline)


async def _audit_dispatch(
    request: Request,
    principal: Principal,
    outcome: DispatchOutcome,
    trace_id: str | None,
) -> None:
    factory = cast(UowFactory | None, getattr(request.app.state, "uow_factory", None))
    if factory is None:
        return
    try:
        async with factory() as uow:
            write_audit(
                uow.session,
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
                action="gateway.dispatch",
                target_type=outcome.intent,
                trace_id=trace_id,
                meta={
                    "intent": outcome.intent,
                    "layer": outcome.layer,
                    "mode": outcome.mode,
                    "agent": outcome.agent,
                    "status": outcome.status,
                },
            )
            await uow.commit()
    except Exception:  # pragma: no cover - audit is best-effort
        logger.warning("gateway dispatch audit failed", exc_info=True)


@router.post(
    "/dispatch",
    response_model=None,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def dispatch(
    payload: DispatchRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    pipeline: Annotated[GatewayPipeline, Depends(get_pipeline)],
) -> StreamingResponse | JSONResponse:
    trace_id = get_trace_id(request)

    async def on_complete(outcome: DispatchOutcome) -> None:
        await _audit_dispatch(request, principal, outcome, trace_id)

    outcome = await pipeline.dispatch(
        payload,
        principal,
        trace_id,
        data_layer=request.app.state.data_layer,
        runner=request.app.state.generation_runner,
        search=request.app.state.search_tool,
        retrieval=getattr(request.app.state, "retrieval", None),
        video_runner=getattr(request.app.state, "video_job_runner", None),
        orchestration_service=getattr(request.app.state, "orchestration_service", None),
        on_complete=on_complete,
    )
    if outcome.stream is not None:
        return sse_response(outcome.stream, kind="gateway")
    return JSONResponse(
        status_code=outcome.status_code,
        content=outcome.body or {},
        headers=outcome.headers or None,
    )
