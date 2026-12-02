"""Authenticated caller identity shared across modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from app.common.scopes import scope_grants


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    tenant_id: UUID
    role: str
    scopes: tuple[str, ...] = field(default_factory=tuple)
    token_type: str = "access"  # access | apikey | service
    subject: str | None = None
    username: str | None = None
    key_id: UUID | None = None

    @property
    def is_service(self) -> bool:
        return self.token_type == "service"

    def has_scopes(self, needed: tuple[str, ...] | list[str]) -> bool:
        return scope_grants(self.scopes, needed)
