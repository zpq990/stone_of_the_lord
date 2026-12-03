from __future__ import annotations

from app.common.scopes import (
    ADMIN_ALL,
    API_KEY_GRANTABLE_USER,
    SALES_RW,
    VIDEO_RW,
    grantable_scopes_for_role,
    jwt_scopes_for_role,
    scope_grants,
)


def test_admin_wildcard_grants_everything():
    assert scope_grants([ADMIN_ALL], ["sales:rw", "account:rw"])
    assert scope_grants(["sales:rw"], ["sales:rw"])
    assert not scope_grants(["sales:rw"], ["research:rw"])


def test_user_cannot_grant_account_scope_to_api_key():
    assert "account:rw" not in grantable_scopes_for_role("user")
    assert SALES_RW in API_KEY_GRANTABLE_USER


def test_user_jwt_has_account_scope():
    assert "account:rw" in jwt_scopes_for_role("user")
    assert "admin:*" in jwt_scopes_for_role("admin")


def test_user_can_access_video_scope():
    assert VIDEO_RW in jwt_scopes_for_role("user")
    assert VIDEO_RW in API_KEY_GRANTABLE_USER
    assert VIDEO_RW in grantable_scopes_for_role("user")
