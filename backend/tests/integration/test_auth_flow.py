from __future__ import annotations


async def test_login_me_refresh_logout(env, create_user):
    user = await create_user("alice", "password123")

    response = await env.client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "password123"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user"]["username"] == "alice"
    assert body["accessToken"]
    assert response.cookies.get("stone_refresh")

    me = await env.client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {body['accessToken']}"},
    )
    assert me.status_code == 200, me.text
    assert me.json()["id"] == str(user.id)
    assert "account:rw" in me.json()["scopes"]

    refreshed = await env.client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.cookies.get("stone_refresh") != response.cookies.get("stone_refresh")

    logout = await env.client.post("/api/v1/auth/logout")
    assert logout.status_code == 204

    after_logout = await env.client.post("/api/v1/auth/refresh")
    assert after_logout.status_code == 401
    assert after_logout.json()["code"] == "invalid_token"


async def test_login_wrong_password(env, create_user):
    await create_user("bob", "password123")
    response = await env.client.post(
        "/api/v1/auth/login",
        json={"username": "bob", "password": "wrong-password"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "invalid_credentials"


async def test_login_rate_limited(env, create_user):
    await create_user("carol", "password123")
    for _ in range(5):
        response = await env.client.post(
            "/api/v1/auth/login",
            json={"username": "carol", "password": "wrong-password"},
        )
        assert response.status_code == 401
    limited = await env.client.post(
        "/api/v1/auth/login",
        json={"username": "carol", "password": "wrong-password"},
    )
    assert limited.status_code == 429
    assert limited.headers["Retry-After"]


async def test_change_password_revokes_refresh_but_not_api_key(env, create_user, login):
    await create_user("dave", "password123")
    login_result = await login("dave", "password123")
    access = login_result["accessToken"]

    created = await env.client.post(
        "/api/v1/apikeys",
        headers={"Authorization": f"Bearer {access}"},
        json={"name": "cli"},
    )
    assert created.status_code == 201, created.text
    plaintext = created.json()["plaintext"]

    changed = await env.client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {access}"},
        json={"oldPassword": "password123", "newPassword": "new-password-123"},
    )
    assert changed.status_code == 204

    # API key survives a password change.
    me = await env.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {plaintext}"})
    assert me.status_code == 200, me.text

    # Old refresh token is dead.
    refreshed = await env.client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 401

    # New password works.
    new_login = await login("dave", "new-password-123")
    assert new_login["accessToken"]


async def test_origin_validation_for_cookie_endpoints(env, create_user):
    await create_user("origin_user", "password123")
    allowed_origin = env.app.state.settings.cors_origin_list[0]

    bad_login = await env.client.post(
        "/api/v1/auth/login",
        headers={"Origin": "http://evil.example"},
        json={"username": "origin_user", "password": "password123"},
    )
    assert bad_login.status_code == 403
    assert bad_login.json()["code"] == "invalid_origin"

    null_login = await env.client.post(
        "/api/v1/auth/login",
        headers={"Origin": "null"},
        json={"username": "origin_user", "password": "password123"},
    )
    assert null_login.status_code == 403
    assert null_login.json()["code"] == "invalid_origin"

    good_login = await env.client.post(
        "/api/v1/auth/login",
        headers={"Origin": allowed_origin},
        json={"username": "origin_user", "password": "password123"},
    )
    assert good_login.status_code == 200, good_login.text

    bad_refresh = await env.client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "http://evil.example"},
    )
    assert bad_refresh.status_code == 403
    assert bad_refresh.json()["code"] == "invalid_origin"

    bad_logout = await env.client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "http://evil.example"},
    )
    assert bad_logout.status_code == 403
    assert bad_logout.json()["code"] == "invalid_origin"

    # Missing Origin (CLI/tests) is allowed.
    refresh = await env.client.post("/api/v1/auth/refresh")
    assert refresh.status_code == 200, refresh.text


async def test_service_token_scopes_have_compatibility_window(env, monkeypatch) -> None:
    token, _ = await env.app.state.auth_service.issue_service_token("svc")
    headers = {"Authorization": f"Bearer {token}"}

    response = await env.client.post(
        "/internal/auth/introspect", headers=headers, json={"token": token}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tokenType"] == "service"
    assert body["scopes"] == ["service:internal", "admin:*"]

    monkeypatch.setattr(env.app.state.settings, "service_token_legacy_admin_scope", False)
    response = await env.client.post(
        "/internal/auth/introspect", headers=headers, json={"token": token}
    )
    assert response.status_code == 200, response.text
    assert response.json()["scopes"] == ["service:internal"]
