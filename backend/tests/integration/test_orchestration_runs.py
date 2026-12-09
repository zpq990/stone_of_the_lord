"""Integration tests for data -> video orchestration runs."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.agents.video.cards import build_card_plan, build_card_plan_payload
from app.agents.video.schemas import VideoJobCreated
from app.auth.models import AuditLog
from app.common.errors import LeaseLost
from app.common.pagination import PageParams
from app.data_layer.models.generation import AgentTask
from app.data_layer.orchestration_maintenance import reconcile_stale_orchestration_runs
from app.data_layer.registry import FilterSet
from tests.conftest import TestEnv as Env

PNG = b"\x89PNG\r\n\x1a\nfake"
MP3 = b"ID3fake-audio"


def _headers(login_result: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_result['accessToken']}"}


async def _upload(
    env: Env,
    headers: dict[str, str],
    *,
    filename: str,
    content: bytes,
    mime: str,
) -> str:
    response = await env.client.post(
        "/api/v1/files",
        headers=headers,
        files={"file": (filename, content, mime)},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _create_card(env: Env, headers: dict[str, str], name: str) -> str:
    response = await env.client.post(
        "/api/v1/agents/sales/cards",
        headers=headers,
        json={"name": name, "company": f"{name}公司"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _create_record(env: Env, headers: dict[str, str], card_id: str, content: str) -> str:
    response = await env.client.post(
        "/api/v1/agents/sales/records",
        headers=headers,
        json={"customerId": card_id, "content": content},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _create_run(
    env: Env,
    headers: dict[str, str],
    *,
    card_ids: list[str],
    image_ids: list[str],
    visit_ids: list[str] | None = None,
    visit_limit: int | None = None,
    audio_id: str | None = None,
    brief: str = "根据客户资料做一段口播视频",
    subtitles: bool | None = None,
    tts: bool | None = None,
    tts_voice: str | None = None,
    tts_rate: str | None = None,
    storyboard: bool | None = None,
    image_source: str | None = None,
    idempotency_key: str | None = None,
) -> Any:
    payload: dict[str, Any] = {
        "brief": brief,
        "customerCardIds": card_ids,
        "imageMaterialIds": image_ids,
    }
    if image_source is not None:
        payload["imageSource"] = image_source
    if visit_ids is not None:
        payload["visitRecordIds"] = visit_ids
    if visit_limit is not None:
        payload["visitLimitPerCustomer"] = visit_limit
    if audio_id is not None:
        payload["audioMaterialId"] = audio_id
    if subtitles is not None:
        payload["subtitles"] = subtitles
    if tts is not None:
        payload["tts"] = tts
    if tts_voice is not None:
        payload["ttsVoice"] = tts_voice
    if tts_rate is not None:
        payload["ttsRate"] = tts_rate
    if storyboard is not None:
        payload["storyboard"] = storyboard
    headers = dict(headers)
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key
    return await env.client.post("/api/v1/agents/orchestration/runs", headers=headers, json=payload)


async def _wait(env: Env) -> None:
    await env.app.state.orchestration_runner.wait_idle()
    await env.app.state.video_job_runner.wait_idle()


def _stub_video_service(
    env: Env,
    monkeypatch,
    *,
    fail: bool = False,
    fail_first: bool = False,
    hold: bool = False,
) -> dict[str, Any]:
    """Create the child video rows without spawning the video runner.

    Background video writes would share the single test connection with the
    orchestration monitor; the real video pipeline is covered separately.
    """
    calls: dict[str, Any] = {
        "count": 0,
        "cancelled": [],
        "cancel_event": asyncio.Event(),
        "started": asyncio.Event(),
        "subtitles": [],
        "tts": [],
        "tts_voice": [],
        "tts_rate": [],
        "storyboard": [],
    }

    async def fake_create_job(
        principal,
        request,
        trace_id,
        *,
        data_context: str | None = None,
        card_data: dict[str, Any] | None = None,
    ) -> VideoJobCreated:
        calls["count"] += 1
        calls["started"].set()
        calls["subtitles"].append(request.subtitles)
        calls["tts"].append(request.tts)
        calls["tts_voice"].append(request.tts_voice)
        calls["tts_rate"].append(request.tts_rate)
        calls["storyboard"].append(request.storyboard)
        calls.setdefault("image_source", []).append(request.image_source)
        calls.setdefault("card_data", []).append(card_data)
        card_plan = None
        if card_data is not None:
            plan = build_card_plan(
                card_data,
                brief=request.brief,
                max_cards=10,
                today=date(2026, 12, 7),
            )
            card_plan = build_card_plan_payload(plan, width=1080, height=1920)
        fail_now = fail or (fail_first and calls["count"] == 1)
        status = "queued" if hold else ("failed" if fail_now else "completed")
        output_id = None if fail_now or hold else uuid4()
        task = await env.app.state.data_layer.create(
            "agent_task",
            principal.tenant_id,
            principal.user_id,
            {
                "type": "video",
                "input": {
                    "brief": request.brief,
                    "imageSource": request.image_source,
                    "imageMaterialIds": [str(item) for item in request.image_material_ids],
                    "subtitles": request.subtitles,
                    "tts": request.tts,
                    "ttsVoice": request.tts_voice,
                    "ttsRate": request.tts_rate,
                    "storyboard": request.storyboard,
                    "dataContext": data_context,
                },
                "status": status,
                "result": {
                    "error": "video_render_failed" if fail_now else None,
                    "message": "boom" if fail_now else None,
                    "model": "llm/mock",
                    "durationSeconds": 10.0,
                    "width": 1280,
                    "height": 720,
                    "hasAudio": True,
                    "progress": 100 if status == "completed" else 0,
                    "stage": "completed" if status == "completed" else "video_queued",
                },
            },
        )
        video = await env.app.state.data_layer.create(
            "video_task",
            principal.tenant_id,
            principal.user_id,
            {
                "agent_task_id": UUID(str(task["id"])),
                "status": status,
                "brief": request.brief,
                "image_source": request.image_source,
                "input_material_ids": [str(item) for item in request.image_material_ids],
                "subtitles": request.subtitles,
                "tts": request.tts,
                "tts_voice": request.tts_voice,
                "tts_rate": request.tts_rate,
                "storyboard": request.storyboard,
                "card_plan": card_plan,
                "progress": 100 if status == "completed" else (30 if fail_now else 0),
                "script": None if fail_now or hold else "fake script",
                "output_material_id": output_id,
                "error": "boom" if fail_now else None,
            },
        )
        job_id = UUID(str(video["id"]))
        task_id = UUID(str(task["id"]))
        return VideoJobCreated(
            job_id=job_id,
            task_id=task_id,
            status=status,
            status_url=f"/api/v1/tasks/{task_id}",
            stream_url=f"/api/v1/stream/{task_id}",
            job_url=f"/api/v1/agents/video/jobs/{job_id}",
        )

    async def fake_cancel(principal, job_id) -> bool:
        calls["cancelled"].append(job_id)
        calls["cancel_event"].set()
        video = await env.app.state.data_layer.get(
            "video_task", job_id, principal.tenant_id, principal.user_id
        )
        await env.app.state.data_layer.update(
            "video_task",
            job_id,
            principal.tenant_id,
            principal.user_id,
            {"status": "failed", "error": "Video task cancelled"},
        )
        await env.app.state.data_layer.update(
            "agent_task",
            UUID(str(video["agent_task_id"])),
            principal.tenant_id,
            principal.user_id,
            {
                "status": "failed",
                "result": {"error": "cancelled", "message": "Video task cancelled"},
            },
        )
        return True

    monkeypatch.setattr(env.app.state.video_service, "create_job", fake_create_job)
    monkeypatch.setattr(env.app.state.video_service, "cancel", fake_cancel)
    return calls


async def _setup_sales_data(env: Env, headers: dict[str, str]) -> tuple[str, str, str, str]:
    card_a = await _create_card(env, headers, "张三")
    card_b = await _create_card(env, headers, "李四")
    record_a = await _create_record(env, headers, card_a, "沟通续约")
    record_b = await _create_record(env, headers, card_b, "演示新品")
    return card_a, card_b, record_a, record_b


async def test_orchestration_run_completes_with_sales_context(env, create_user, login, monkeypatch):
    calls = _stub_video_service(env, monkeypatch)
    await create_user("orch_ok")
    headers = _headers(await login("orch_ok"))
    card_a, card_b, record_a, record_b = await _setup_sales_data(env, headers)
    image1 = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    image2 = await _upload(env, headers, filename="b.png", content=PNG, mime="image/png")
    audio = await _upload(env, headers, filename="v.mp3", content=MP3, mime="audio/mpeg")

    created = await _create_run(
        env,
        headers,
        card_ids=[card_a, card_b],
        image_ids=[image1, image2],
        visit_ids=[record_a, record_b],
        audio_id=audio,
        subtitles=True,
    )
    assert created.status_code == 202, created.text
    body = created.json()
    assert body["status"] == "queued"
    assert body["runId"] and body["taskId"]
    assert body["statusUrl"] == f"/api/v1/tasks/{body['taskId']}"
    assert body["streamUrl"] == f"/api/v1/stream/{body['taskId']}"

    await _wait(env)

    detail = await env.client.get(
        f"/api/v1/agents/orchestration/runs/{body['runId']}", headers=headers
    )
    assert detail.status_code == 200, detail.text
    run = detail.json()
    assert run["status"] == "completed"
    assert run["progress"] == 100
    assert run["videoJobId"] and run["outputMaterialId"]
    assert [step["name"] for step in run["steps"]] == ["collect", "video"]
    assert all(step["status"] == "completed" for step in run["steps"])
    assert [item["name"] for item in run["sources"]["customers"]] == ["张三", "李四"]
    assert len(run["sources"]["visits"]) == 2

    task = await env.client.get(f"/api/v1/tasks/{body['taskId']}", headers=headers)
    assert task.status_code == 200, task.text
    task_body = task.json()
    assert task_body["status"] == "completed"
    assert task_body["progress"] == 100
    assert task_body["result"]["resultId"] == body["runId"]
    assert task_body["result"]["videoJobId"] == run["videoJobId"]

    video = await env.client.get(f"/api/v1/agents/video/jobs/{run['videoJobId']}", headers=headers)
    assert video.status_code == 200, video.text
    assert video.json()["status"] == "completed"
    assert video.json()["script"]
    assert video.json()["subtitles"] is True
    assert calls["subtitles"] == [True]

    child_task = await env.client.get(f"/api/v1/tasks/{run['videoAgentTaskId']}", headers=headers)
    assert child_task.status_code == 200, child_task.text
    assert child_task.json()["input"]["subtitles"] is True
    data_context = child_task.json()["input"]["dataContext"]
    assert "张三" in data_context and "演示新品" in data_context


async def test_orchestration_tts_passthrough(env, create_user, login, monkeypatch):
    calls = _stub_video_service(env, monkeypatch)
    await create_user("orch_tts")
    headers = _headers(await login("orch_tts"))
    card = await _create_card(env, headers, "TTS 客户")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    created = await _create_run(
        env,
        headers,
        card_ids=[card],
        image_ids=[image],
        tts=True,
        tts_voice="zh-CN-YunxiNeural",
        tts_rate="+10%",
    )
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    run = (await env.client.get(body["runUrl"], headers=headers)).json()
    assert run["status"] == "completed"
    video = await env.client.get(f"/api/v1/agents/video/jobs/{run['videoJobId']}", headers=headers)
    assert video.status_code == 200, video.text
    assert video.json()["tts"] is True
    assert video.json()["ttsVoice"] == "zh-CN-YunxiNeural"
    assert video.json()["ttsRate"] == "+10%"
    assert calls["tts"] == [True]
    assert calls["tts_voice"] == ["zh-CN-YunxiNeural"]
    assert calls["tts_rate"] == ["+10%"]

    child_task = await env.client.get(f"/api/v1/tasks/{run['videoAgentTaskId']}", headers=headers)
    assert child_task.json()["input"]["tts"] is True
    assert child_task.json()["input"]["ttsVoice"] == "zh-CN-YunxiNeural"
    assert child_task.json()["input"]["ttsRate"] == "+10%"


async def test_orchestration_storyboard_passthrough(env, create_user, login, monkeypatch):
    calls = _stub_video_service(env, monkeypatch)
    await create_user("orch_storyboard")
    headers = _headers(await login("orch_storyboard"))
    card = await _create_card(env, headers, "分镜客户")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    created = await _create_run(env, headers, card_ids=[card], image_ids=[image], storyboard=True)
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    run = (await env.client.get(body["runUrl"], headers=headers)).json()
    assert run["status"] == "completed"
    video = await env.client.get(f"/api/v1/agents/video/jobs/{run['videoJobId']}", headers=headers)
    assert video.status_code == 200, video.text
    assert video.json()["storyboard"] is True
    assert calls["storyboard"] == [True]

    child_task = await env.client.get(f"/api/v1/tasks/{run['videoAgentTaskId']}", headers=headers)
    assert child_task.json()["input"]["storyboard"] is True


async def test_orchestration_rejects_tts_with_audio(env, create_user, login, monkeypatch):
    _stub_video_service(env, monkeypatch)
    await create_user("orch_tts_conflict")
    headers = _headers(await login("orch_tts_conflict"))
    card = await _create_card(env, headers, "冲突客户")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    audio = await _upload(env, headers, filename="v.mp3", content=MP3, mime="audio/mpeg")

    created = await _create_run(
        env, headers, card_ids=[card], image_ids=[image], audio_id=audio, tts=True
    )
    assert created.status_code == 400, created.text
    assert created.json()["details"]["reason"] == "tts_audio_conflict"


async def test_orchestration_auto_visits_and_manual_empty(env, create_user, login, monkeypatch):
    _stub_video_service(env, monkeypatch)
    await create_user("orch_visits")
    headers = _headers(await login("orch_visits"))
    card = await _create_card(env, headers, "王五")
    for index in range(3):
        await _create_record(env, headers, card, f"第 {index + 1} 次拜访")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    auto = await _create_run(
        env,
        headers,
        card_ids=[card],
        image_ids=[image],
        visit_limit=2,
    )
    assert auto.status_code == 202, auto.text
    await _wait(env)
    auto_detail = (await env.client.get(auto.json()["runUrl"], headers=headers)).json()
    assert auto_detail["status"] == "completed"
    assert len(auto_detail["sources"]["visits"]) == 2

    manual = await _create_run(
        env,
        headers,
        card_ids=[card],
        image_ids=[image],
        visit_ids=[],
        visit_limit=5,
    )
    assert manual.status_code == 202, manual.text
    await _wait(env)
    manual_detail = (await env.client.get(manual.json()["runUrl"], headers=headers)).json()
    assert manual_detail["status"] == "completed"
    assert manual_detail["sources"]["visits"] == []


async def test_orchestration_validation_and_isolation(env, create_user, login, monkeypatch):
    _stub_video_service(env, monkeypatch)
    await create_user("orch_owner")
    await create_user("orch_other")
    owner_headers = _headers(await login("orch_owner"))
    other_headers = _headers(await login("orch_other"))
    card = await _create_card(env, owner_headers, "赵六")
    other_card = await _create_card(env, other_headers, "外部客户")
    image = await _upload(env, owner_headers, filename="a.png", content=PNG, mime="image/png")

    foreign = await _create_run(env, owner_headers, card_ids=[other_card], image_ids=[image])
    assert foreign.status_code == 404, foreign.text

    record = await _create_record(env, owner_headers, card, "正常记录")
    other_card_owned = await _create_card(env, owner_headers, "钱二")
    unselected_record = await _create_record(env, owner_headers, other_card_owned, "未被选中的记录")
    other_record = await _create_record(env, other_headers, other_card, "他人记录")

    mismatch = await _create_run(
        env,
        owner_headers,
        card_ids=[card],
        image_ids=[image],
        visit_ids=[unselected_record],
    )
    assert mismatch.status_code == 400, mismatch.text

    foreign_record = await _create_run(
        env,
        owner_headers,
        card_ids=[card],
        image_ids=[image],
        visit_ids=[other_record],
    )
    assert foreign_record.status_code == 404, foreign_record.text

    duplicate = await _create_run(env, owner_headers, card_ids=[card, card], image_ids=[image])
    assert duplicate.status_code == 400, duplicate.text

    created = await _create_run(
        env, owner_headers, card_ids=[card], image_ids=[image], visit_ids=[record]
    )
    assert created.status_code == 202, created.text
    await _wait(env)
    hidden = await env.client.get(created.json()["runUrl"], headers=other_headers)
    assert hidden.status_code == 404
    listed = await env.client.get("/api/v1/agents/orchestration/runs", headers=other_headers)
    assert listed.status_code == 200
    assert listed.json()["items"] == []


async def test_orchestration_accepts_empty_images_from_library(
    env, create_user, login, monkeypatch
):
    calls = _stub_video_service(env, monkeypatch)
    await create_user("orch_auto")
    headers = _headers(await login("orch_auto"))
    card = await _create_card(env, headers, "自动素材客户")
    await _upload(env, headers, filename="library.png", content=PNG, mime="image/png")

    created = await _create_run(env, headers, card_ids=[card], image_ids=[])
    assert created.status_code == 202, created.text
    await _wait(env)
    assert calls["count"] == 1

    detail = await env.client.get(created.json()["runUrl"], headers=headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["status"] == "completed"
    assert body["imageMaterialIds"] == []
    assert body["imageSelection"] is None


async def test_orchestration_rejects_empty_images_without_library(
    env, create_user, login, monkeypatch
):
    _stub_video_service(env, monkeypatch)
    await create_user("orch_auto_empty")
    headers = _headers(await login("orch_auto_empty"))
    card = await _create_card(env, headers, "无素材客户")

    created = await _create_run(env, headers, card_ids=[card], image_ids=[])

    assert created.status_code == 400, created.text
    assert created.json()["details"]["reason"] == "no_image_materials"


async def test_orchestration_requires_both_scopes(env, create_user, login):
    await create_user("orch_scope")
    headers = _headers(await login("orch_scope"))
    card = await _create_card(env, headers, "孙七")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    for scopes in (["video:rw"], ["sales:rw"]):
        key = await env.client.post(
            "/api/v1/apikeys",
            headers=headers,
            json={"name": f"only-{scopes[0]}", "scopes": scopes},
        )
        assert key.status_code == 201, key.text
        response = await _create_run(
            env,
            {"X-API-Key": key.json()["plaintext"]},
            card_ids=[card],
            image_ids=[image],
        )
        assert response.status_code == 403, response.text
        assert response.json()["details"]["required"] == ["sales:rw", "video:rw"]


async def test_orchestration_failure_propagates(env, create_user, login, monkeypatch):
    calls = _stub_video_service(env, monkeypatch, fail=True)
    await create_user("orch_fail")
    headers = _headers(await login("orch_fail"))
    card = await _create_card(env, headers, "周八")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    created = await _create_run(env, headers, card_ids=[card], image_ids=[image])
    assert created.status_code == 202, created.text
    await _wait(env)

    detail = (await env.client.get(created.json()["runUrl"], headers=headers)).json()
    assert detail["status"] == "failed"
    assert detail["error"]
    assert detail["attempts"] == 1
    assert calls["count"] == 2
    video_step = next(step for step in detail["steps"] if step["name"] == "video")
    assert video_step["status"] == "failed"

    task = await env.client.get(f"/api/v1/tasks/{created.json()['taskId']}", headers=headers)
    assert task.json()["status"] == "failed"


async def test_orchestration_dispatch_async_and_audit(env, create_user, login, monkeypatch):
    await create_user("orch_dispatch")
    headers = _headers(await login("orch_dispatch"))
    card = await _create_card(env, headers, "吴九")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    runner = env.app.state.orchestration_runner
    monkeypatch.setattr(runner, "submit", lambda *args, **kwargs: None)

    response = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers=headers,
        json={
            "input": "用客户数据做一段口播视频",
            "intent": "orchestration",
            "responseMode": "async",
            "payload": {"customerCardIds": [card], "imageMaterialIds": [image]},
        },
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["mode"] == "async"
    assert body["agent"] == "orchestration"
    assert body["runId"] and body["taskId"]

    async with env.session_factory() as session:
        audits = list(
            (await session.execute(select(AuditLog).where(AuditLog.action == "gateway.dispatch")))
            .scalars()
            .all()
        )
    assert any(audit.meta.get("intent") == "orchestration" for audit in audits)

    sync = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers=headers,
        json={"input": "用客户数据做视频", "intent": "orchestration", "responseMode": "sync"},
    )
    assert sync.status_code == 400

    unauth = await env.client.post(
        "/api/v1/gateway/dispatch",
        json={"input": "用客户数据做视频", "intent": "orchestration"},
    )
    assert unauth.status_code == 401


async def test_orchestration_stream_progress(env, create_user, login):
    from uuid import UUID, uuid4

    await create_user("orch_stream")
    headers = _headers(await login("orch_stream"))
    me = await env.client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    tenant_id = UUID("00000000-0000-0000-0000-000000000000")
    user_id = UUID(me.json()["id"])

    task = await env.app.state.data_layer.create(
        "agent_task",
        tenant_id,
        user_id,
        {
            "type": "orchestration",
            "input": {"brief": "stream"},
            "status": "running",
            "result": {
                "runId": str(uuid4()),
                "progress": 42,
                "stage": "rendering",
                "videoTaskId": str(uuid4()),
            },
        },
    )
    task_id = UUID(str(task["id"]))

    async def finish() -> None:
        await asyncio.sleep(0.2)
        await env.app.state.data_layer.update(
            "agent_task",
            task_id,
            tenant_id,
            user_id,
            {"status": "completed", "result": {"runId": "r", "progress": 100}},
        )

    finisher = asyncio.create_task(finish())
    try:
        async with env.client.stream(
            "GET", f"/api/v1/stream/{task_id}", headers=headers
        ) as response:
            assert response.status_code == 200
            text = ""
            async for chunk in response.aiter_text():
                text += chunk
                if "event: done" in text:
                    break
    finally:
        await finisher
    assert "event: progress" in text
    assert '"progress":42' in text.replace(" ", "")
    assert '"run_id"' in text


async def test_orchestration_reconciliation_marks_stale_failed(env, create_user, login):
    from uuid import UUID

    await create_user("orch_reconcile")
    headers = _headers(await login("orch_reconcile"))
    me = (await env.client.get("/api/v1/auth/me", headers=headers)).json()
    tenant = UUID("00000000-0000-0000-0000-000000000000")
    user = UUID(me["id"])
    task = await env.app.state.data_layer.create(
        "agent_task",
        tenant,
        user,
        {"type": "orchestration", "input": {}, "status": "running"},
    )
    run = await env.app.state.data_layer.create(
        "orchestration_run",
        tenant,
        user,
        {
            "agent_task_id": UUID(str(task["id"])),
            "status": "running",
            "brief": "stale",
            "progress": 40,
        },
    )
    await env.app.state.data_layer.create(
        "orchestration_step",
        tenant,
        user,
        {
            "run_id": UUID(str(run["id"])),
            "seq": 1,
            "name": "video",
            "status": "running",
            "progress": 40,
        },
    )

    await reconcile_stale_orchestration_runs(env.app.state.uow_factory)

    refreshed = await env.app.state.data_layer.get(
        "orchestration_run", UUID(str(run["id"])), tenant, user
    )
    assert refreshed["status"] == "failed"
    assert refreshed["error"] == "server_restarted"
    refreshed_task = await env.app.state.data_layer.get(
        "agent_task", UUID(str(task["id"])), tenant, user
    )
    assert refreshed_task["status"] == "failed"


async def test_orchestration_list_status_filter(env, create_user, login, monkeypatch):
    _stub_video_service(env, monkeypatch)
    await create_user("orch_list")
    headers = _headers(await login("orch_list"))
    card = await _create_card(env, headers, "郑十")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    for _ in range(2):
        created = await _create_run(env, headers, card_ids=[card], image_ids=[image])
        assert created.status_code == 202, created.text
        await _wait(env)

    completed = await env.client.get(
        "/api/v1/agents/orchestration/runs",
        headers=headers,
        params={"status": "completed"},
    )
    assert completed.status_code == 200, completed.text
    assert len(completed.json()["items"]) == 2
    assert all(item["status"] == "completed" for item in completed.json()["items"])

    bad = await env.client.get(
        "/api/v1/agents/orchestration/runs", headers=headers, params={"status": "nope"}
    )
    assert bad.status_code == 400


async def _wait_started(calls: dict[str, Any]) -> None:
    await asyncio.wait_for(calls["started"].wait(), timeout=5)
    await asyncio.sleep(0.1)


async def test_orchestration_cancel_stops_child_video(
    env, create_user, login, monkeypatch, serialized_data_layer
):
    calls = _stub_video_service(env, monkeypatch, hold=True)
    monkeypatch.setattr(
        env.app.state.orchestration_runner.settings, "orchestration_poll_seconds", 1.0
    )
    await create_user("orch_cancel")
    headers = _headers(await login("orch_cancel"))
    card = await _create_card(env, headers, "孙七")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    created = await _create_run(env, headers, card_ids=[card], image_ids=[image])
    assert created.status_code == 202, created.text
    await _wait_started(calls)

    cancelled = await env.client.post(
        f"/api/v1/agents/orchestration/runs/{created.json()['runId']}/cancel",
        headers=headers,
    )
    assert cancelled.status_code == 200, cancelled.text
    body = cancelled.json()
    assert body["status"] == "failed"
    assert body["stage"] == "cancelled"
    assert body["error"]
    assert body["videoJobId"]
    assert calls["cancelled"] and calls["cancelled"][0] == UUID(body["videoJobId"])

    refreshed = (await env.client.get(created.json()["runUrl"], headers=headers)).json()
    video_step = next(step for step in refreshed["steps"] if step["name"] == "video")
    assert video_step["status"] == "failed"
    task = await env.client.get(f"/api/v1/tasks/{created.json()['taskId']}", headers=headers)
    assert task.json()["status"] == "failed"

    repeated = await env.client.post(
        f"/api/v1/agents/orchestration/runs/{created.json()['runId']}/cancel",
        headers=headers,
    )
    assert repeated.status_code == 409
    await _wait(env)


async def test_orchestration_remote_cancel_stops_child_video(
    env, create_user, login, monkeypatch, serialized_data_layer
):
    calls = _stub_video_service(env, monkeypatch, hold=True)
    monkeypatch.setattr(
        env.app.state.orchestration_runner.settings, "orchestration_poll_seconds", 1.0
    )
    user = await create_user("orch_remote_cancel")
    headers = _headers(await login("orch_remote_cancel"))
    card = await _create_card(env, headers, "周八")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    created = await _create_run(env, headers, card_ids=[card], image_ids=[image])
    assert created.status_code == 202, created.text
    await _wait_started(calls)
    # Let the initial child-creation writes finish so the simulation below does
    # not overlap them on the single shared test connection.
    await asyncio.sleep(0.3)

    run_id = UUID(created.json()["runId"])
    task_id = UUID(created.json()["taskId"])
    sentinel = "remote cancel sentinel"
    result = {"stage": "cancelled", "error": "cancelled", "message": sentinel}
    # Simulate worker B: it cannot signal this process's asyncio.Event, so it
    # only writes the terminal state to the database.
    await env.app.state.data_layer.update(
        "orchestration_run",
        run_id,
        user.tenant_id,
        user.id,
        {"status": "failed", "error": "cancelled", "result": result},
        publish_event=False,
        audit=False,
    )
    await env.app.state.data_layer.update(
        "agent_task",
        task_id,
        user.tenant_id,
        user.id,
        {"status": "failed", "result": result},
        publish_event=False,
        audit=False,
    )

    await asyncio.wait_for(calls["cancel_event"].wait(), timeout=5)
    await _wait(env)

    run = await env.app.state.data_layer.get("orchestration_run", run_id, user.tenant_id, user.id)
    assert run["status"] == "failed"
    assert run["result"]["stage"] == "cancelled"
    assert run["result"]["message"] == sentinel
    video_job_id = run.get("video_task_id")
    assert video_job_id is not None
    assert UUID(str(video_job_id)) in calls["cancelled"]

    video = await env.app.state.data_layer.get(
        "video_task", UUID(str(video_job_id)), user.tenant_id, user.id
    )
    assert video["status"] == "failed"
    child = await env.app.state.data_layer.get(
        "agent_task", UUID(str(video["agent_task_id"])), user.tenant_id, user.id
    )
    assert child["status"] == "failed"
    parent = await env.app.state.data_layer.get("agent_task", task_id, user.tenant_id, user.id)
    assert parent["status"] == "failed"


async def test_orchestration_steps_carry_owner_and_reject_stale_writes(
    env, create_user, login, monkeypatch, serialized_data_layer
):
    calls = _stub_video_service(env, monkeypatch, hold=True)
    monkeypatch.setattr(
        env.app.state.orchestration_runner.settings, "orchestration_poll_seconds", 1.0
    )
    user = await create_user("orch_step_fence")
    headers = _headers(await login("orch_step_fence"))
    card = await _create_card(env, headers, "钱九")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    created = await _create_run(env, headers, card_ids=[card], image_ids=[image])
    assert created.status_code == 202, created.text
    await _wait_started(calls)
    await asyncio.sleep(0.3)

    run_id = UUID(created.json()["runId"])
    page = await env.app.state.data_layer.list(
        "orchestration_step",
        user.tenant_id,
        user.id,
        PageParams(limit=10),
        FilterSet(equals={"run_id": run_id}),
    )
    steps = {str(step["name"]): step for step in page.items}
    owner = env.app.state.settings.instance_id
    assert set(steps) == {"collect", "video"}
    assert all(step["owner_id"] == owner for step in steps.values())

    video_step_id = UUID(str(steps["video"]["id"]))
    before = await env.app.state.data_layer.get(
        "orchestration_step", video_step_id, user.tenant_id, user.id
    )
    # A stale worker that lost the run lease can no longer advance the step.
    with pytest.raises(LeaseLost):
        await env.app.state.data_layer.update(
            "orchestration_step",
            video_step_id,
            user.tenant_id,
            user.id,
            {"status": "completed", "progress": 100},
            expected={"owner_id": "worker-b", "status": ("queued", "running")},
        )
    after = await env.app.state.data_layer.get(
        "orchestration_step", video_step_id, user.tenant_id, user.id
    )
    assert after["owner_id"] == owner
    assert after["status"] == before["status"]
    assert after["progress"] == before["progress"]

    cancelled = await env.client.post(
        f"/api/v1/agents/orchestration/runs/{run_id}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text
    await _wait(env)


async def test_orchestration_retry_creates_new_run(env, create_user, login, monkeypatch):
    calls = _stub_video_service(env, monkeypatch, fail=True)
    await create_user("orch_retry")
    headers = _headers(await login("orch_retry"))
    card = await _create_card(env, headers, "冯六")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    created = await _create_run(
        env,
        headers,
        card_ids=[card],
        image_ids=[image],
        subtitles=True,
        tts=True,
        storyboard=True,
    )
    assert created.status_code == 202, created.text
    await _wait(env)
    old = (await env.client.get(created.json()["runUrl"], headers=headers)).json()
    assert old["status"] == "failed"

    retried = await env.client.post(
        f"/api/v1/agents/orchestration/runs/{created.json()['runId']}/retry",
        headers=headers,
    )
    assert retried.status_code == 202, retried.text
    new_body = retried.json()
    assert new_body["runId"] != created.json()["runId"]
    await _wait(env)
    new_detail = (await env.client.get(new_body["runUrl"], headers=headers)).json()
    assert new_detail["status"] == "failed"
    assert new_detail["id"] != old["id"]
    old_again = (await env.client.get(created.json()["runUrl"], headers=headers)).json()
    assert old_again["status"] == "failed"
    assert calls["count"] == 4
    # Retry rebuilds the child request from the stored input payload.
    assert calls["subtitles"] == [True, True, True, True]
    assert calls["tts"] == [True, True, True, True]
    assert calls["storyboard"] == [True, True, True, True]

    hold_calls = _stub_video_service(env, monkeypatch, hold=True)
    monkeypatch.setattr(
        env.app.state.orchestration_runner.settings, "orchestration_poll_seconds", 1.0
    )
    running = await _create_run(env, headers, card_ids=[card], image_ids=[image])
    assert running.status_code == 202, running.text
    await _wait_started(hold_calls)
    conflict = await env.client.post(
        f"/api/v1/agents/orchestration/runs/{running.json()['runId']}/retry",
        headers=headers,
    )
    assert conflict.status_code == 409
    await env.client.post(
        f"/api/v1/agents/orchestration/runs/{running.json()['runId']}/cancel",
        headers=headers,
    )
    assert hold_calls["cancelled"]
    await _wait(env)


async def test_orchestration_cancel_and_retry_isolation(env, create_user, login, monkeypatch):
    calls = _stub_video_service(env, monkeypatch, hold=True)
    monkeypatch.setattr(
        env.app.state.orchestration_runner.settings, "orchestration_poll_seconds", 1.0
    )
    await create_user("orch_owner")
    await create_user("orch_intruder")
    owner_headers = _headers(await login("orch_owner"))
    intruder_headers = _headers(await login("orch_intruder"))
    card = await _create_card(env, owner_headers, "陈五")
    image = await _upload(env, owner_headers, filename="a.png", content=PNG, mime="image/png")
    created = await _create_run(env, owner_headers, card_ids=[card], image_ids=[image])
    assert created.status_code == 202, created.text
    await _wait_started(calls)

    for action in ("cancel", "retry"):
        response = await env.client.post(
            f"/api/v1/agents/orchestration/runs/{created.json()['runId']}/{action}",
            headers=intruder_headers,
        )
        assert response.status_code == 404, (action, response.text)

    await env.client.post(
        f"/api/v1/agents/orchestration/runs/{created.json()['runId']}/cancel",
        headers=owner_headers,
    )
    await _wait(env)


async def test_orchestration_auto_retry_recovers(env, create_user, login, monkeypatch):
    calls = _stub_video_service(env, monkeypatch, fail_first=True)
    await create_user("orch_auto_retry")
    headers = _headers(await login("orch_auto_retry"))
    card = await _create_card(env, headers, "褚四")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    created = await _create_run(env, headers, card_ids=[card], image_ids=[image])
    assert created.status_code == 202, created.text
    await _wait(env)

    detail = (await env.client.get(created.json()["runUrl"], headers=headers)).json()
    assert detail["status"] == "completed"
    assert detail["attempts"] == 1
    assert calls["count"] == 2
    assert calls["cancelled"] == []


async def test_orchestration_generate_cards_passes_snapshot(env, create_user, login, monkeypatch):
    calls = _stub_video_service(env, monkeypatch)
    await create_user("orch_cards")
    headers = _headers(await login("orch_cards"))
    card = await _create_card(env, headers, "卡片客户")
    await _create_record(env, headers, card, "确认下周续约，对价格还有一点顾虑")

    created = await _create_run(
        env,
        headers,
        card_ids=[card],
        image_ids=[],
        image_source="generate",
        brief="12 月客户回访回顾",
    )
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = (await env.client.get(body["runUrl"], headers=headers)).json()
    assert detail["status"] == "completed", detail
    assert detail["imageSource"] == "generate"
    assert detail["imageMaterialIds"] == []
    assert detail["imageSelection"] is None
    plan = detail["cardPlan"]
    assert plan["source"] == "pillow"
    assert plan["width"] == 1080 and plan["height"] == 1920
    assert [item["kind"] for item in plan["cards"]] == ["cover", "customer", "summary"]
    assert plan["cards"][1]["title"] == "卡片客户"
    assert plan["cards"][1]["visitCount"] == 1

    assert calls["image_source"] == ["generate"]
    snapshot = calls["card_data"][0]
    assert snapshot["customers"][0]["name"] == "卡片客户"
    assert snapshot["visits"][0]["excerpt"] == "确认下周续约，对价格还有一点顾虑"

    child_task = await env.client.get(
        f"/api/v1/tasks/{detail['videoAgentTaskId']}", headers=headers
    )
    assert child_task.status_code == 200, child_task.text
    child_input = child_task.json()["input"]
    assert child_input["imageSource"] == "generate"
    assert child_input["imageMaterialIds"] == []


async def test_orchestration_rejects_cards_with_images(env, create_user, login, monkeypatch):
    _stub_video_service(env, monkeypatch)
    await create_user("orch_cards_conflict")
    headers = _headers(await login("orch_cards_conflict"))
    card = await _create_card(env, headers, "冲突客户")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    created = await _create_run(
        env,
        headers,
        card_ids=[card],
        image_ids=[image],
        image_source="generate",
    )
    assert created.status_code == 400, created.text
    assert created.json()["details"]["reason"] == "image_source_conflict"


async def test_orchestration_duplicate_key_reuses_run_after_redis_record_lost(
    env, create_user, login, monkeypatch
) -> None:
    _stub_video_service(env, monkeypatch)
    user = await create_user("orch_idem")
    headers = _headers(await login("orch_idem"))
    card = await _create_card(env, headers, "幂等客户")
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    key = "orch-dup-1"

    first = await _create_run(env, headers, card_ids=[card], image_ids=[image], idempotency_key=key)
    assert first.status_code == 202, first.text
    body = first.json()
    await _wait(env)

    await env.app.state.redis.delete(f"idem:{user.id}:{key}")
    replay = await _create_run(
        env, headers, card_ids=[card], image_ids=[image], idempotency_key=key
    )
    assert replay.status_code == 202, replay.text
    assert replay.json()["runId"] == body["runId"]
    assert replay.json()["taskId"] == body["taskId"]

    async with env.session_factory() as session:
        tasks = (
            (
                await session.execute(
                    select(AgentTask).where(
                        AgentTask.user_id == user.id,
                        AgentTask.type == "orchestration",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(tasks) == 1
    assert tasks[0].idempotency_key is not None
    assert len(tasks[0].idempotency_key) == 64

    runs = await env.app.state.data_layer.list(
        "orchestration_run",
        user.tenant_id,
        user.id,
        PageParams(limit=10),
    )
    assert len(runs.items) == 1
    await _wait(env)
