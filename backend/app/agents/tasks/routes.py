"""Task status endpoint (agent_task read-only view)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends

from app.auth.deps import get_principal
from app.common.principal import Principal
from app.common.schemas import CamelModel
from app.data_layer.deps import get_data_layer
from app.data_layer.service import DataLayerService

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])


class TaskOut(CamelModel):
    id: UUID
    type: str
    status: str
    input: dict[str, Any]
    result: dict[str, Any] | None = None
    trace_id: str | None = None
    created_at: datetime
    updated_at: datetime


@router.get("/{task_id}", response_model=TaskOut)
async def get_task(
    task_id: UUID,
    principal: Annotated[Principal, Depends(get_principal)],
    data_layer: Annotated[DataLayerService, Depends(get_data_layer)],
) -> TaskOut:
    result = await data_layer.get("agent_task", task_id, principal.tenant_id, principal.user_id)
    return TaskOut.model_validate(result)
