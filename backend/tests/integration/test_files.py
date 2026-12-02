from __future__ import annotations


async def test_file_upload_download_and_meta(env, create_user, login):
    await create_user("nina")
    result = await login("nina")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    uploaded = await env.client.post(
        "/api/v1/files",
        headers=headers,
        files={"file": ("note.txt", b"hello world", "text/plain")},
    )
    assert uploaded.status_code == 201, uploaded.text
    meta = uploaded.json()
    assert meta["filename"] == "note.txt"
    assert meta["sizeBytes"] == 11
    assert meta["mimeType"] == "text/plain"

    downloaded = await env.client.get(f"/api/v1/files/{meta['id']}", headers=headers)
    assert downloaded.status_code == 200
    assert downloaded.content == b"hello world"

    metadata = await env.client.get(f"/api/v1/files/{meta['id']}/meta", headers=headers)
    assert metadata.status_code == 200
    assert metadata.json()["checksum"] == meta["checksum"]


async def test_file_rejects_unsupported_mime(env, create_user, login):
    await create_user("olga")
    result = await login("olga")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    rejected = await env.client.post(
        "/api/v1/files",
        headers=headers,
        files={"file": ("payload.bin", b"\x00\x01", "application/octet-stream")},
    )
    assert rejected.status_code == 400
    assert rejected.json()["code"] == "validation_error"


async def test_file_is_user_isolated(env, create_user, login):
    await create_user("pablo")
    await create_user("quinn")
    pablo_headers = {"Authorization": f"Bearer {(await login('pablo'))['accessToken']}"}
    quinn_headers = {"Authorization": f"Bearer {(await login('quinn'))['accessToken']}"}

    uploaded = await env.client.post(
        "/api/v1/files",
        headers=pablo_headers,
        files={"file": ("secret.txt", b"private", "text/plain")},
    )
    material_id = uploaded.json()["id"]

    hidden = await env.client.get(f"/api/v1/files/{material_id}", headers=quinn_headers)
    assert hidden.status_code == 404
