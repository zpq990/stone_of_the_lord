"""Pydantic base model with camelCase aliases."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.common.casing import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )
