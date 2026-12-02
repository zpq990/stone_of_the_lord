"""Data-layer service dependency."""

from __future__ import annotations

from typing import cast

from fastapi import Request

from app.common.errors import ServiceUnavailable
from app.data_layer.service import DataLayerService


def get_data_layer(request: Request) -> DataLayerService:
    service = getattr(request.app.state, "data_layer", None)
    if service is None:
        raise ServiceUnavailable("Data layer is not configured")
    return cast(DataLayerService, service)
