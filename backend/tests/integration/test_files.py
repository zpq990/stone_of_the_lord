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

    listing = await env.client.get("/api/v1/files", headers=quinn_headers)
    assert listing.status_code == 200
    assert listing.json()["items"] == []


async def test_file_list_filters_paginates_and_isolates(env, create_user, login):
    await create_user("rita")
    result = await login("rita")
    headers = {"Authorization": f"Bearer {result['accessToken']}"}

    image_ids: list[str] = []
    for name in ("first.png", "second.png"):
        uploaded = await env.client.post(
            "/api/v1/files",
            headers=headers,
            files={"file": (name, b"\x89PNG\r\n\x1a\n", "image/png")},
        )
        assert uploaded.status_code == 201, uploaded.text
        image_ids.append(uploaded.json()["id"])
    audio = await env.client.post(
        "/api/v1/files",
        headers=headers,
        files={"file": ("voice.mp3", b"ID3", "audio/mpeg")},
    )
    assert audio.status_code == 201, audio.text

    images = await env.client.get("/api/v1/files?type=image", headers=headers)
    assert images.status_code == 200, images.text
    payload = images.json()
    assert {item["id"] for item in payload["items"]} == set(image_ids)
    assert payload["hasMore"] is False
    assert payload["nextCursor"] is None
    assert payload["items"][0]["source"] == "user_upload"
    assert payload["items"][0]["downloadUrl"] == f"/api/v1/files/{payload['items'][0]['id']}"

    audios = await env.client.get("/api/v1/files?type=audio", headers=headers)
    assert audios.status_code == 200
    assert [item["id"] for item in audios.json()["items"]] == [audio.json()["id"]]

    first_page = await env.client.get("/api/v1/files?limit=2", headers=headers)
    assert first_page.status_code == 200
    assert len(first_page.json()["items"]) == 2
    assert first_page.json()["hasMore"] is True
    cursor = first_page.json()["nextCursor"]
    assert cursor

    second_page = await env.client.get(f"/api/v1/files?limit=2&cursor={cursor}", headers=headers)
    assert second_page.status_code == 200
    collected = [item["id"] for item in first_page.json()["items"]] + [
        item["id"] for item in second_page.json()["items"]
    ]
    assert set(collected) == {*image_ids, audio.json()["id"]}

    rejected = await env.client.get("/api/v1/files?type=unknown", headers=headers)
    assert rejected.status_code == 400
    assert rejected.json()["code"] == "validation_error"
