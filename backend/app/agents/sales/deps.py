"""Sales agent dependencies."""

from __future__ import annotations

from fastapi import Request

from app.agents.sales.service import SalesAgentService
from app.data_layer.service import DataLayerService


def get_sales_service(request: Request) -> SalesAgentService:
    data_layer: DataLayerService = request.app.state.data_layer
    return SalesAgentService(data_layer)
