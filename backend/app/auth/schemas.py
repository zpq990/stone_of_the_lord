"""Auth/account API schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.common.schemas import CamelModel


class LoginRequest(CamelModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserInfo(CamelModel):
    id: UUID
    username: str
    role: str
    scopes: list[str]


class LoginResponse(CamelModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserInfo


class ChangePasswordRequest(CamelModel):
    old_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class ApiKeyCreateRequest(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    scopes: list[str] | None = None


class ApiKeyView(CamelModel):
    id: UUID
    name: str
    key_prefix: str
    scopes: list[str]
    status: str
    expires_at: datetime
    last_used_at: datetime | None = None
    created_at: datetime


class ApiKeyCreatedView(ApiKeyView):
    plaintext: str


class ApiKeyListResponse(CamelModel):
    items: list[ApiKeyView]
    next_cursor: str | None = None
    has_more: bool


class IntrospectRequest(CamelModel):
    token: str = Field(min_length=1)


class IntrospectResponse(CamelModel):
    active: bool
    sub: str | None = None
    tenant_id: str | None = None
    role: str | None = None
    scopes: list[str] = Field(default_factory=list)
    token_type: str | None = None
    exp: int | None = None
    reason: str | None = None
