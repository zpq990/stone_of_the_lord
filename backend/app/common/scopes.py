"""Scope constants and grant rules."""

from __future__ import annotations

from collections.abc import Iterable

ACCOUNT_RW = "account:rw"
SALES_RW = "sales:rw"
RESEARCH_RW = "research:rw"
COPYWRITING_RW = "copywriting:rw"
VIDEO_RW = "video:rw"
DATA_READ = "data:read"
ADMIN_ALL = "admin:*"
# Service tokens are only accepted by /internal/** routes; they are not
# administrators and must not be granted user-facing scopes.
SERVICE_INTERNAL = "service:internal"

USER_JWT_SCOPES: tuple[str, ...] = (
    ACCOUNT_RW,
    SALES_RW,
    RESEARCH_RW,
    COPYWRITING_RW,
    VIDEO_RW,
)
ADMIN_JWT_SCOPES: tuple[str, ...] = (
    ADMIN_ALL,
    ACCOUNT_RW,
    SALES_RW,
    RESEARCH_RW,
    COPYWRITING_RW,
    VIDEO_RW,
    DATA_READ,
)
API_KEY_GRANTABLE_USER: frozenset[str] = frozenset(
    {SALES_RW, RESEARCH_RW, COPYWRITING_RW, VIDEO_RW}
)
API_KEY_GRANTABLE_ADMIN: frozenset[str] = frozenset(
    {ADMIN_ALL, ACCOUNT_RW, SALES_RW, RESEARCH_RW, COPYWRITING_RW, VIDEO_RW, DATA_READ}
)


def scope_grants(granted: Iterable[str], needed: Iterable[str]) -> bool:
    granted_set = set(granted)
    if ADMIN_ALL in granted_set:
        return True
    return set(needed).issubset(granted_set)


def jwt_scopes_for_role(role: str) -> tuple[str, ...]:
    return ADMIN_JWT_SCOPES if role == "admin" else USER_JWT_SCOPES


def grantable_scopes_for_role(role: str) -> frozenset[str]:
    return API_KEY_GRANTABLE_ADMIN if role == "admin" else API_KEY_GRANTABLE_USER
