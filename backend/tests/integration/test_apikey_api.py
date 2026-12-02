from __future__ import annotations


async def test_api_key_create_list_use_revoke(env, create_user, login):
    await create_user("erin")
    result = await login("erin")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    created = await env.client.post(
        "/api/v1/apikeys",
        headers=headers,
        json={"name": "laptop", "scopes": ["sales:rw"]},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["plaintext"].startswith("sk-")
    assert body["keyPrefix"] == body["plaintext"][:11]
    assert body["scopes"] == ["sales:rw"]

    listed = await env.client.get("/api/v1/apikeys", headers=headers)
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1
    assert items[0]["keyPrefix"] == body["keyPrefix"]
    assert "plaintext" not in items[0]

    me = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": body["plaintext"]})
    assert me.status_code == 200, me.text
    assert me.json()["username"] == "erin"

    revoked = await env.client.post(f"/api/v1/apikeys/{body['id']}/revoke", headers=headers)
    assert revoked.status_code == 204

    rejected = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": body["plaintext"]})
    assert rejected.status_code == 401
    assert rejected.json()["code"] == "api_key_revoked"


async def test_api_key_rotate_invalidates_old(env, create_user, login):
    await create_user("frank")
    result = await login("frank")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    created = await env.client.post("/api/v1/apikeys", headers=headers, json={"name": "desktop"})
    assert created.status_code == 201, created.text
    old_key = created.json()

    rotated = await env.client.post(f"/api/v1/apikeys/{old_key['id']}/rotate", headers=headers)
    assert rotated.status_code == 200, rotated.text
    new_key = rotated.json()
    assert new_key["plaintext"] != old_key["plaintext"]

    old_me = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": old_key["plaintext"]})
    assert old_me.status_code == 401
    assert old_me.json()["code"] == "api_key_revoked"

    new_me = await env.client.get("/api/v1/auth/me", headers={"X-API-Key": new_key["plaintext"]})
    assert new_me.status_code == 200, new_me.text


async def test_user_cannot_grant_account_scope(env, create_user, login):
    await create_user("gina")
    result = await login("gina")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    response = await env.client.post(
        "/api/v1/apikeys",
        headers=headers,
        json={"name": "bad", "scopes": ["account:rw"]},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "insufficient_scope"
