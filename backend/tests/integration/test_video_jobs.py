"""Integration tests for the video agent and gateway dispatch."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.agents.generation import video_slot_key
from app.agents.video.cards import resolve_font_path
from app.agents.video.renderer import VideoRenderError
from app.agents.video.schemas import VideoJobCreate
from app.agents.video.tts import MockTTSProvider
from app.agents.video.types import SpeechBoundary
from app.auth.models import AuditLog
from app.common.principal import Principal
from app.data_layer.models.generation import AgentTask
from tests.conftest import TestEnv as Env
from tests.fakes.llm import ScriptedLLMClient
from tests.fakes.video import FakeVideoRenderer

PNG = b"\x89PNG\r\n\x1a\nfake"
MP3 = b"ID3fake-audio"
SCRIPT = "第一句。第二句。第三句。"
STORYBOARD = (
    '{"shots":[{"sentenceStart":1,"sentenceEnd":1,"visual":"开场"},'
    '{"sentenceStart":2,"sentenceEnd":3,"visual":"展开"}]}'
)


class _WordTTSProvider(MockTTSProvider):
    """Mock provider that reports word boundaries, keeping punctuation attached."""

    async def synthesize(
        self,
        text: str,
        path: Path,
        *,
        voice: str | None = None,
        rate: str | None = None,
    ) -> list[SpeechBoundary]:
        boundaries = await super().synthesize(text, path, voice=voice, rate=rate)
        words: list[SpeechBoundary] = []
        for boundary in boundaries:
            word_texts: list[str] = []
            for character in boundary.text:
                if character in "。！？!?；;，,、：:" and word_texts:
                    word_texts[-1] += character
                else:
                    word_texts.append(character)
            step = (boundary.end - boundary.start) / len(word_texts)
            for offset, word_text in enumerate(word_texts):
                words.append(
                    SpeechBoundary(
                        start=round(boundary.start + step * offset, 4),
                        end=round(boundary.start + step * (offset + 1), 4),
                        text=word_text,
                        kind="word",
                    )
                )
        return words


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


async def _create_job(
    env: Env,
    headers: dict[str, str],
    *,
    brief: str = "用图片做一段口播",
    image_ids: list[str],
    audio_id: str | None = None,
    model: str | None = None,
    subtitles: bool | None = None,
    tts: bool | None = None,
    tts_voice: str | None = None,
    tts_rate: str | None = None,
    storyboard: bool | None = None,
    idempotency_key: str | None = None,
) -> Any:
    payload: dict[str, Any] = {"brief": brief, "imageMaterialIds": image_ids}
    if audio_id is not None:
        payload["audioMaterialId"] = audio_id
    if model is not None:
        payload["model"] = model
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
    return await env.client.post("/api/v1/agents/video/jobs", headers=headers, json=payload)


async def _wait(env: Env) -> None:
    await env.app.state.video_job_runner.wait_idle()


async def test_video_job_completes_with_audio(env, create_user, login):
    await create_user("video_ok")
    headers = _headers(await login("video_ok"))
    image1 = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    image2 = await _upload(env, headers, filename="b.png", content=PNG, mime="image/png")
    audio = await _upload(env, headers, filename="voice.mp3", content=MP3, mime="audio/mpeg")

    created = await _create_job(env, headers, image_ids=[image1, image2], audio_id=audio)
    assert created.status_code == 202, created.text
    body = created.json()
    job_id = body["jobId"]
    task_id = body["taskId"]
    assert body["status"] == "queued"
    assert body["statusUrl"] == f"/api/v1/tasks/{task_id}"
    assert body["streamUrl"] == f"/api/v1/stream/{task_id}"

    await _wait(env)

    task = await env.client.get(f"/api/v1/tasks/{task_id}", headers=headers)
    assert task.status_code == 200, task.text
    task_body = task.json()
    assert task_body["status"] == "completed"
    assert task_body["progress"] == 100
    assert task_body["result"]["resultId"] == job_id

    detail = await env.client.get(f"/api/v1/agents/video/jobs/{job_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    job = detail.json()
    assert job["status"] == "completed"
    assert job["progress"] == 100
    assert job["script"]
    assert job["outputMaterialId"]
    assert len(job["inputs"]) == 3
    assert {item["role"] for item in job["inputs"]} == {"image", "audio"}

    download = await env.client.get(job["downloadUrl"], headers=headers)
    assert download.status_code == 200
    assert download.content == b"fake-mp4"

    renderer = env.app.state.video_job_runner.renderer
    assert isinstance(renderer, FakeVideoRenderer)
    spec = renderer.last_spec
    assert spec is not None
    assert spec.width == 1280 and spec.height == 720
    assert spec.duration == 10.0
    assert spec.has_audio is True
    assert len(spec.images) == 2


async def test_video_job_without_audio_uses_default_duration(env, create_user, login):
    await create_user("video_silent")
    headers = _headers(await login("video_silent"))
    image1 = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    image2 = await _upload(env, headers, filename="b.png", content=PNG, mime="image/png")

    created = await _create_job(env, headers, image_ids=[image1, image2])
    assert created.status_code == 202, created.text
    await _wait(env)

    renderer = env.app.state.video_job_runner.renderer
    assert isinstance(renderer, FakeVideoRenderer)
    spec = renderer.last_spec
    assert spec is not None
    assert spec.audio is None
    assert spec.duration == 6.0
    assert spec.has_audio is False
    assert spec.subtitles is None


async def test_video_job_burns_subtitles(env, create_user, login):
    await create_user("video_subtitles")
    headers = _headers(await login("video_subtitles"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    created = await _create_job(env, headers, image_ids=[image], subtitles=True)
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "completed"
    assert detail.json()["subtitles"] is True
    assert detail.json()["subtitleTiming"]["source"] == "estimated"

    task = await env.client.get(f"/api/v1/tasks/{body['taskId']}", headers=headers)
    assert task.json()["result"]["hasSubtitles"] is True

    renderer = env.app.state.video_job_runner.renderer
    assert isinstance(renderer, FakeVideoRenderer)
    spec = renderer.last_spec
    assert spec is not None
    assert spec.subtitles is not None
    assert spec.subtitles.name == "subtitles.ass"
    assert renderer.last_subtitle_text is not None
    assert "[Script Info]" in renderer.last_subtitle_text
    assert "[V4+ Styles]" in renderer.last_subtitle_text
    assert "Dialogue: 0," in renderer.last_subtitle_text


async def test_video_job_generates_tts_voiceover(env, create_user, login):
    await create_user("video_tts")
    headers = _headers(await login("video_tts"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    created = await _create_job(env, headers, image_ids=[image], tts=True)
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    assert detail.status_code == 200, detail.text
    job = detail.json()
    assert job["status"] == "completed"
    assert job["tts"] is True
    assert job["audioMaterialId"] is None
    assert [item["role"] for item in job["inputs"]] == ["image"]

    task = await env.client.get(f"/api/v1/tasks/{body['taskId']}", headers=headers)
    assert task.json()["result"]["hasTts"] is True
    assert task.json()["result"]["audioSource"] == "tts"
    assert task.json()["result"]["hasAudio"] is True

    runner = env.app.state.video_job_runner
    assert isinstance(runner.tts_provider, MockTTSProvider)
    assert runner.tts_provider.last_text
    renderer = runner.renderer
    assert isinstance(renderer, FakeVideoRenderer)
    spec = renderer.last_spec
    assert spec is not None
    assert spec.audio is not None
    assert spec.audio.name == "voice.wav"
    assert spec.has_audio is True
    assert renderer.last_audio_size is not None and renderer.last_audio_size > 0


async def test_video_job_tts_options_and_persisted_selection(env, create_user, login):
    await create_user("video_tts_options")
    headers = _headers(await login("video_tts_options"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    options = await env.client.get("/api/v1/agents/video/tts/options", headers=headers)
    assert options.status_code == 200, options.text
    body = options.json()
    assert body["defaultVoice"] == "zh-CN-XiaoxiaoNeural"
    assert body["defaultRate"] == "+0%"
    assert "zh-CN-YunxiNeural" in [voice["id"] for voice in body["voices"]]
    assert "+20%" in body["rates"]

    created = await _create_job(
        env,
        headers,
        image_ids=[image],
        tts=True,
        tts_voice="zh-CN-YunxiNeural",
        tts_rate="+20%",
    )
    assert created.status_code == 202, created.text
    job_body = created.json()
    await _wait(env)

    detail = await env.client.get(f"/api/v1/agents/video/jobs/{job_body['jobId']}", headers=headers)
    assert detail.status_code == 200, detail.text
    job = detail.json()
    assert job["ttsVoice"] == "zh-CN-YunxiNeural"
    assert job["ttsRate"] == "+20%"

    task = await env.client.get(f"/api/v1/tasks/{job_body['taskId']}", headers=headers)
    assert task.json()["input"]["ttsVoice"] == "zh-CN-YunxiNeural"
    assert task.json()["input"]["ttsRate"] == "+20%"

    provider = env.app.state.video_job_runner.tts_provider
    assert isinstance(provider, MockTTSProvider)
    assert provider.last_voice == "zh-CN-YunxiNeural"
    assert provider.last_rate == "+20%"


async def test_video_job_rejects_invalid_tts_options(env, create_user, login):
    await create_user("video_tts_invalid")
    headers = _headers(await login("video_tts_invalid"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    bad_voice = await _create_job(
        env,
        headers,
        image_ids=[image],
        tts=True,
        tts_voice="not-a-real-voice",
    )
    assert bad_voice.status_code == 400, bad_voice.text
    assert bad_voice.json()["details"]["reason"] == "tts_voice_not_supported"

    bad_rate = await _create_job(
        env,
        headers,
        image_ids=[image],
        tts=True,
        tts_rate="+999%",
    )
    assert bad_rate.status_code == 400, bad_rate.text
    assert bad_rate.json()["details"]["reason"] == "tts_rate_not_supported"

    no_tts = await _create_job(
        env,
        headers,
        image_ids=[image],
        tts=False,
        tts_voice="zh-CN-YunxiNeural",
    )
    assert no_tts.status_code == 400, no_tts.text
    assert no_tts.json()["details"]["reason"] == "tts_options_require_tts"


async def test_video_job_storyboard_with_tts_persists_plan_and_timing(
    env, create_user, login, monkeypatch
):
    await create_user("video_storyboard")
    headers = _headers(await login("video_storyboard"))
    image1 = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    image2 = await _upload(env, headers, filename="b.png", content=PNG, mime="image/png")
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(
        runner,
        "llm_client",
        ScriptedLLMClient(script=SCRIPT, storyboard=STORYBOARD),
    )

    created = await _create_job(
        env,
        headers,
        image_ids=[image1, image2],
        subtitles=True,
        tts=True,
        storyboard=True,
    )
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    assert detail.status_code == 200, detail.text
    job = detail.json()
    assert job["status"] == "completed"
    assert job["storyboard"] is True

    timing = job["subtitleTiming"]
    assert timing["source"] == "tts"
    assert timing["words"] == []
    assert [cue["text"] for cue in timing["cues"]] == ["第一句", "第二句", "第三句"]
    assert timing["cues"][0]["start"] == 0.0
    assert timing["cues"][1]["start"] == pytest.approx(timing["cues"][0]["end"])

    plan = job["storyboardPlan"]
    assert plan["source"] == "llm"
    assert len(plan["shots"]) == 2
    assert [shot["imageIndexes"] for shot in plan["shots"]] == [[0], [1]]
    assert plan["shots"][0]["start"] == 0.0
    assert plan["shots"][1]["start"] == pytest.approx(timing["cues"][1]["start"])
    assert plan["shots"][-1]["end"] == 10.0
    assert plan["shots"][0]["text"] == "第一句"

    renderer = env.app.state.video_job_runner.renderer
    assert isinstance(renderer, FakeVideoRenderer)
    spec = renderer.last_spec
    assert spec is not None
    assert len(spec.image_durations) == 2
    assert sum(spec.image_durations) == pytest.approx(spec.duration)
    assert renderer.last_subtitle_text is not None
    assert renderer.last_subtitle_text.count("Dialogue: 0,") == 3

    task = await env.client.get(f"/api/v1/tasks/{body['taskId']}", headers=headers)
    result = task.json()["result"]
    assert result["hasStoryboard"] is True
    assert result["storyboardSource"] == "llm"
    assert result["timingSource"] == "tts"
    assert result["shotCount"] == 2
    assert result["cueCount"] == 3


async def test_video_job_persists_word_level_timing(env, create_user, login, monkeypatch):
    await create_user("video_word_timing")
    headers = _headers(await login("video_word_timing"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(
        runner,
        "llm_client",
        ScriptedLLMClient(script=SCRIPT, storyboard=STORYBOARD),
    )
    monkeypatch.setattr(runner, "tts_provider", _WordTTSProvider())

    created = await _create_job(
        env,
        headers,
        image_ids=[image],
        subtitles=True,
        tts=True,
        storyboard=True,
    )
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    assert detail.status_code == 200, detail.text
    timing = detail.json()["subtitleTiming"]
    assert timing["source"] == "tts"
    assert len(timing["words"]) == 9
    assert "".join(word["text"] for word in timing["words"]) == SCRIPT
    assert timing["words"][0]["start"] == 0.0
    assert timing["words"][-1]["end"] == pytest.approx(timing["cues"][-1]["end"])


async def test_video_job_storyboard_falls_back_when_llm_invalid(
    env, create_user, login, monkeypatch
):
    await create_user("video_storyboard_fallback")
    headers = _headers(await login("video_storyboard_fallback"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(
        runner,
        "llm_client",
        ScriptedLLMClient(script=SCRIPT, storyboard="not json"),
    )

    created = await _create_job(env, headers, image_ids=[image], storyboard=True, subtitles=True)
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    job = (
        await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    ).json()
    assert job["status"] == "completed"
    assert job["storyboardPlan"]["source"] == "fallback"
    assert job["subtitleTiming"]["source"] == "estimated"


async def test_video_job_storyboard_with_uploaded_audio_uses_estimated_timing(
    env, create_user, login, monkeypatch
):
    await create_user("video_storyboard_audio")
    headers = _headers(await login("video_storyboard_audio"))
    image1 = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    image2 = await _upload(env, headers, filename="b.png", content=PNG, mime="image/png")
    audio = await _upload(env, headers, filename="voice.mp3", content=MP3, mime="audio/mpeg")
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(
        runner,
        "llm_client",
        ScriptedLLMClient(script=SCRIPT, storyboard=STORYBOARD),
    )

    created = await _create_job(
        env, headers, image_ids=[image1, image2], audio_id=audio, storyboard=True
    )
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    job = (
        await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    ).json()
    assert job["status"] == "completed"
    assert job["subtitleTiming"]["source"] == "estimated"
    assert job["storyboardPlan"]["source"] == "llm"
    renderer = env.app.state.video_job_runner.renderer
    assert isinstance(renderer, FakeVideoRenderer)
    assert renderer.last_spec is not None
    assert renderer.last_spec.subtitles is None


async def test_video_job_storyboard_survives_llm_failure(env, create_user, login, monkeypatch):
    await create_user("video_storyboard_error")
    headers = _headers(await login("video_storyboard_error"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(
        runner,
        "llm_client",
        ScriptedLLMClient(script=SCRIPT, storyboard_error=RuntimeError("boom")),
    )

    created = await _create_job(env, headers, image_ids=[image], storyboard=True)
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    job = (
        await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    ).json()
    assert job["status"] == "completed"
    assert job["storyboardPlan"]["source"] == "fallback"
    assert job["subtitleTiming"]["source"] == "estimated"
    assert job["subtitleTiming"]["cues"]


async def test_video_job_rejects_tts_with_uploaded_audio(env, create_user, login):
    await create_user("video_tts_conflict")
    headers = _headers(await login("video_tts_conflict"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    audio = await _upload(env, headers, filename="voice.mp3", content=MP3, mime="audio/mpeg")

    created = await _create_job(env, headers, image_ids=[image], audio_id=audio, tts=True)
    assert created.status_code == 400, created.text
    assert created.json()["details"]["reason"] == "tts_audio_conflict"


async def test_video_job_rejects_tts_when_provider_unavailable(
    env, create_user, login, monkeypatch
):
    await create_user("video_tts_unavailable")
    headers = _headers(await login("video_tts_unavailable"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    monkeypatch.setattr(env.app.state.video_job_runner, "tts_provider", None)

    created = await _create_job(env, headers, image_ids=[image], tts=True)
    assert created.status_code == 503, created.text
    assert created.json()["details"]["reason"] == "tts_unavailable"


async def test_video_job_failure_marks_task_failed_and_releases_slot(env, create_user, login):
    user = await create_user("video_fail")
    headers = _headers(await login("video_fail"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    renderer = env.app.state.video_job_runner.renderer
    assert isinstance(renderer, FakeVideoRenderer)
    renderer.fail = VideoRenderError("video_render_failed", "boom")

    created = await _create_job(env, headers, image_ids=[image])
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["status"] == "failed"
    assert "boom" in detail.json()["error"]

    task = await env.client.get(f"/api/v1/tasks/{body['taskId']}", headers=headers)
    assert task.json()["status"] == "failed"
    assert task.json()["result"]["error"] == "video_render_failed"
    assert await env.redis.zcard(video_slot_key(user.id)) == 0


async def test_video_job_rejects_bad_inputs(env, create_user, login, monkeypatch):
    await create_user("video_bad")
    headers = _headers(await login("video_bad"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    text = await _upload(env, headers, filename="note.txt", content=b"hi", mime="text/plain")
    audio = await _upload(env, headers, filename="voice.mp3", content=MP3, mime="audio/mpeg")

    monkeypatch.setattr(env.app.state.settings, "video_auto_material_enabled", False)
    no_images = await env.client.post(
        "/api/v1/agents/video/jobs", headers=headers, json={"brief": "x"}
    )
    assert no_images.status_code == 400
    assert no_images.json()["details"]["reason"] == "no_images"

    duplicated = await _create_job(env, headers, image_ids=[image, image])
    assert duplicated.status_code == 400

    wrong_type = await _create_job(env, headers, image_ids=[text])
    assert wrong_type.status_code == 400
    assert wrong_type.json()["details"]["expectedType"] == "image"

    audio_as_image = await _create_job(env, headers, image_ids=[audio])
    assert audio_as_image.status_code == 400

    image_as_audio = await _create_job(env, headers, image_ids=[image], audio_id=image)
    assert image_as_audio.status_code == 400

    monkeypatch.setattr(env.app.state.settings, "video_max_images", 1)
    too_many = await _create_job(env, headers, image_ids=[image, image])
    assert too_many.status_code == 400


async def _list_images(env: Env, headers: dict[str, str]) -> list[dict]:
    response = await env.client.get(
        "/api/v1/files", headers=headers, params={"type": "image", "limit": 10}
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def test_video_job_auto_selects_from_library(env, create_user, login, monkeypatch):
    await create_user("video_auto")
    headers = _headers(await login("video_auto"))
    for name in ("a.png", "b.png", "c.png"):
        await _upload(env, headers, filename=name, content=PNG, mime="image/png")
    items = await _list_images(env, headers)
    assert len(items) == 3
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(
        runner,
        "llm_client",
        ScriptedLLMClient(script=SCRIPT, selection='{"images":[3,1,2]}'),
    )

    created = await _create_job(env, headers, image_ids=[])
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = (
        await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    ).json()
    assert detail["status"] == "completed"
    expected = [items[2]["id"], items[0]["id"], items[1]["id"]]
    assert detail["imageMaterialIds"] == expected
    selection = detail["imageSelection"]
    assert selection["mode"] == "auto"
    assert selection["source"] == "llm"
    assert selection["requested"] == 0
    assert selection["target"] == 5
    assert selection["candidates"] == 3
    assert selection["selected"] == expected
    assert selection["autoMaterialIds"] == expected

    renderer = env.app.state.video_job_runner.renderer
    assert isinstance(renderer, FakeVideoRenderer)
    assert renderer.last_spec is not None
    assert len(renderer.last_spec.images) == 3

    task = (await env.client.get(f"/api/v1/tasks/{body['taskId']}", headers=headers)).json()
    assert task["input"]["imageMaterialIds"] == expected
    assert task["input"]["imageSelection"]["mode"] == "auto"


async def test_video_job_tops_up_partial_selection(env, create_user, login, monkeypatch):
    await create_user("video_auto_partial")
    headers = _headers(await login("video_auto_partial"))
    for name in ("a.png", "b.png", "c.png"):
        await _upload(env, headers, filename=name, content=PNG, mime="image/png")
    items = await _list_images(env, headers)
    user_image = items[1]["id"]
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(
        runner,
        "llm_client",
        ScriptedLLMClient(script=SCRIPT, selection='{"images":[1,2]}'),
    )

    created = await _create_job(env, headers, image_ids=[user_image])
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = (
        await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    ).json()
    expected = [user_image, items[0]["id"], items[2]["id"]]
    assert detail["imageMaterialIds"] == expected
    selection = detail["imageSelection"]
    assert selection["mode"] == "mixed"
    assert selection["source"] == "llm"
    assert selection["requested"] == 1
    assert selection["candidates"] == 2
    assert selection["autoMaterialIds"] == expected[1:]


async def test_video_job_material_selection_falls_back_on_invalid_json(
    env, create_user, login, monkeypatch
):
    await create_user("video_auto_invalid")
    headers = _headers(await login("video_auto_invalid"))
    for name in ("a.png", "b.png", "c.png"):
        await _upload(env, headers, filename=name, content=PNG, mime="image/png")
    items = await _list_images(env, headers)
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(
        runner,
        "llm_client",
        ScriptedLLMClient(script=SCRIPT, selection="not json"),
    )

    created = await _create_job(env, headers, image_ids=[])
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = (
        await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    ).json()
    assert detail["status"] == "completed"
    assert detail["imageSelection"]["source"] == "fallback"
    assert detail["imageMaterialIds"] == [item["id"] for item in items]


async def test_video_job_material_selection_survives_llm_error(
    env, create_user, login, monkeypatch
):
    await create_user("video_auto_error")
    headers = _headers(await login("video_auto_error"))
    for name in ("a.png", "b.png"):
        await _upload(env, headers, filename=name, content=PNG, mime="image/png")
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(
        runner,
        "llm_client",
        ScriptedLLMClient(script=SCRIPT, selection_error=RuntimeError("boom")),
    )

    created = await _create_job(env, headers, image_ids=[])
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = (
        await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    ).json()
    assert detail["status"] == "completed"
    assert detail["imageSelection"]["source"] == "fallback"
    assert len(detail["imageMaterialIds"]) == 2


async def test_video_job_rejects_empty_images_without_library(env, create_user, login):
    await create_user("video_auto_empty")
    headers = _headers(await login("video_auto_empty"))

    created = await _create_job(env, headers, image_ids=[])

    assert created.status_code == 400, created.text
    assert created.json()["details"]["reason"] == "no_image_materials"


async def test_video_job_manual_selection_records_state(env, create_user, login, monkeypatch):
    await create_user("video_manual")
    headers = _headers(await login("video_manual"))
    ids = []
    for index in range(5):
        ids.append(
            await _upload(env, headers, filename=f"{index}.png", content=PNG, mime="image/png")
        )
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(runner, "llm_client", ScriptedLLMClient(script=SCRIPT))

    created = await _create_job(env, headers, image_ids=ids)
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = (
        await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=headers)
    ).json()
    selection = detail["imageSelection"]
    assert selection["mode"] == "manual"
    assert selection["source"] == "none"
    assert selection["requested"] == 5
    assert selection["candidates"] == 0
    assert selection["selected"] == ids


async def test_video_job_auto_selection_is_user_isolated(env, create_user, login, monkeypatch):
    await create_user("video_auto_owner")
    await create_user("video_auto_other")
    owner_headers = _headers(await login("video_auto_owner"))
    other_headers = _headers(await login("video_auto_other"))
    owner_ids = [
        await _upload(
            env, owner_headers, filename=f"owner-{index}.png", content=PNG, mime="image/png"
        )
        for index in range(2)
    ]
    other_id = await _upload(
        env, other_headers, filename="other.png", content=PNG, mime="image/png"
    )
    runner = env.app.state.video_job_runner
    monkeypatch.setattr(runner, "llm_client", ScriptedLLMClient(script=SCRIPT))

    created = await _create_job(env, other_headers, image_ids=[])
    assert created.status_code == 202, created.text
    body = created.json()
    await _wait(env)

    detail = (
        await env.client.get(f"/api/v1/agents/video/jobs/{body['jobId']}", headers=other_headers)
    ).json()
    assert detail["imageMaterialIds"] == [other_id]
    assert not set(detail["imageMaterialIds"]) & set(owner_ids)


async def test_video_jobs_are_user_isolated(env, create_user, login):
    await create_user("video_owner")
    await create_user("video_other")
    owner_headers = _headers(await login("video_owner"))
    other_headers = _headers(await login("video_other"))
    image = await _upload(env, owner_headers, filename="a.png", content=PNG, mime="image/png")
    created = await _create_job(env, owner_headers, image_ids=[image])
    body = created.json()
    await _wait(env)

    hidden = await env.client.get(
        f"/api/v1/agents/video/jobs/{body['jobId']}", headers=other_headers
    )
    assert hidden.status_code == 404
    hidden_file = await env.client.get(f"/api/v1/files/{body['jobId']}", headers=other_headers)
    assert hidden_file.status_code == 404
    listed = await env.client.get("/api/v1/agents/video/jobs", headers=other_headers)
    assert listed.status_code == 200
    assert listed.json()["items"] == []


async def test_video_list_and_status_filter(env, create_user, login):
    await create_user("video_list")
    headers = _headers(await login("video_list"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    created = await _create_job(env, headers, image_ids=[image], brief="第一条视频")
    await _wait(env)

    listed = await env.client.get(
        "/api/v1/agents/video/jobs", headers=headers, params={"status": "completed"}
    )
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == created.json()["jobId"]
    assert items[0]["brief"] == "第一条视频"

    empty = await env.client.get(
        "/api/v1/agents/video/jobs", headers=headers, params={"status": "running"}
    )
    assert empty.json()["items"] == []


async def test_video_stream_emits_progress(env, create_user, login):
    user = await create_user("video_stream")
    headers = _headers(await login("video_stream"))
    async with env.session_factory() as session:
        from uuid import uuid4

        task = AgentTask(
            tenant_id=user.tenant_id,
            user_id=user.id,
            type="video",
            input={"brief": "x"},
            status="running",
            result={
                "videoTaskId": str(uuid4()),
                "progress": 42,
                "stage": "rendering",
            },
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)
        task_id = task.id

    async def finish() -> None:
        await asyncio.sleep(0.2)
        async with env.session_factory() as session:
            row = await session.get(AgentTask, task_id)
            assert row is not None
            row.status = "completed"
            row.result = {"resultId": "done-1", "progress": 100}
            await session.commit()

    finisher = asyncio.create_task(finish())
    response = await env.client.get(f"/api/v1/stream/{task_id}", headers=headers)
    await finisher

    assert response.status_code == 200
    assert "event: meta" in response.text
    assert "event: progress" in response.text
    assert '"progress":42' in response.text
    assert '"stage":"rendering"' in response.text
    assert "event: done" in response.text


async def test_video_upload_with_video_only_api_key(env, create_user, login):
    await create_user("video_key")
    headers = _headers(await login("video_key"))
    created = await env.client.post(
        "/api/v1/apikeys",
        headers=headers,
        json={"name": "video-only", "scopes": ["video:rw"]},
    )
    assert created.status_code == 201, created.text
    api_key = created.json()["plaintext"]

    uploaded = await env.client.post(
        "/api/v1/files",
        headers={"X-API-Key": api_key},
        files={"file": ("a.png", PNG, "image/png")},
    )
    assert uploaded.status_code == 201, uploaded.text


async def test_dispatch_video_async_and_audit(env, create_user, login, monkeypatch):
    await create_user("dispatch_video_ok")
    headers = _headers(await login("dispatch_video_ok"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    runner = env.app.state.video_job_runner
    captured: dict[str, Any] = {}

    async def submit_without_background(
        principal,
        *,
        brief,
        inputs,
        model,
        trace_id,
        data_context=None,
        subtitles=False,
        tts=False,
        tts_voice=None,
        tts_rate=None,
        storyboard=False,
        image_source="library",
        card_data=None,
        idempotency_key=None,
    ):
        from uuid import UUID

        captured["tts"] = tts
        captured["storyboard"] = storyboard
        task = await env.app.state.data_layer.create(
            "agent_task",
            principal.tenant_id,
            principal.user_id,
            {
                "type": "video",
                "input": {"brief": brief},
                "status": "queued",
                "trace_id": trace_id,
            },
            trace_id=trace_id,
        )
        job = await env.app.state.data_layer.create(
            "video_task",
            principal.tenant_id,
            principal.user_id,
            {
                "agent_task_id": UUID(str(task["id"])),
                "status": "queued",
                "brief": brief,
                "input_material_ids": [str(item.id) for item in inputs.images],
                "progress": 0,
            },
            trace_id=trace_id,
        )
        return task, job

    monkeypatch.setattr(runner, "submit", submit_without_background)

    response = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers=headers,
        json={
            "input": "用这张图做一段口播",
            "intent": "video",
            "responseMode": "async",
            "payload": {"imageMaterialIds": [image], "tts": True, "storyboard": True},
        },
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["mode"] == "async"
    assert body["agent"] == "video"
    assert body["jobId"]
    assert body["taskId"]
    assert captured["tts"] is True
    assert captured["storyboard"] is True

    task = await env.client.get(body["statusUrl"], headers=headers)
    assert task.status_code == 200
    assert task.json()["status"] == "queued"

    async with env.session_factory() as session:
        audits = list(
            (await session.execute(select(AuditLog).where(AuditLog.action == "gateway.dispatch")))
            .scalars()
            .all()
        )
    assert audits
    assert audits[-1].meta["intent"] == "video"
    assert audits[-1].meta["mode"] == "async"
    assert audits[-1].meta["status"] == "accepted"


async def test_dispatch_video_rejects_sync_and_scope(env, create_user, login):
    await create_user("dispatch_video_bad")
    headers = _headers(await login("dispatch_video_bad"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")

    sync = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers=headers,
        json={
            "input": "剪个视频",
            "intent": "video",
            "responseMode": "sync",
            "payload": {"imageMaterialIds": [image]},
        },
    )
    assert sync.status_code == 400
    assert sync.json()["code"] == "validation_error"

    key = await env.client.post(
        "/api/v1/apikeys",
        headers=headers,
        json={"name": "sales-only", "scopes": ["sales:rw"]},
    )
    key_headers = {"X-API-Key": key.json()["plaintext"]}
    forbidden = await env.client.post(
        "/api/v1/gateway/dispatch",
        headers=key_headers,
        json={"input": "剪个视频", "intent": "video", "payload": {"imageMaterialIds": [image]}},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["details"]["required"] == ["video:rw"]

    unauth = await env.client.post(
        "/api/v1/gateway/dispatch",
        json={"input": "剪个视频", "intent": "video", "payload": {"imageMaterialIds": [image]}},
    )
    assert unauth.status_code == 401


async def test_video_job_rejects_generate_without_card_data(env, create_user, login):
    await create_user("video_cards_guard")
    headers = _headers(await login("video_cards_guard"))

    response = await env.client.post(
        "/api/v1/agents/video/jobs",
        headers=headers,
        json={"brief": "生成卡片", "imageSource": "generate", "imageMaterialIds": []},
    )

    assert response.status_code == 400, response.text
    assert response.json()["details"]["reason"] == "card_data_required"


async def test_video_job_generates_data_cards(env, create_user):
    try:
        resolve_font_path()
    except VideoRenderError:
        pytest.skip("no CJK font available on this machine")

    user = await create_user("video_cards")
    principal = Principal(
        user_id=user.id,
        tenant_id=user.tenant_id,
        role=user.role,
        scopes=("video:rw",),
    )
    snapshot = {
        "customers": [
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "name": "张三",
                "company": "甲公司",
                "title": "采购总监",
                "tags": ["VIP"],
                "visitCount": 1,
            }
        ],
        "visits": [
            {
                "id": "22222222-2222-2222-2222-222222222222",
                "customerId": "11111111-1111-1111-1111-111111111111",
                "visitedAt": "2026-12-05T10:00:00+00:00",
                "result": "有意向",
                "excerpt": "确认下周续约。",
            }
        ],
        "truncated": False,
    }

    created = await env.app.state.video_service.create_job(
        principal,
        VideoJobCreate(
            brief="12 月客户回访回顾",
            image_source="generate",
            storyboard=True,
        ),
        None,
        card_data=snapshot,
    )
    await _wait(env)

    row = await env.app.state.data_layer.get(
        "video_task", created.job_id, principal.tenant_id, principal.user_id
    )
    assert row["status"] == "completed", row.get("error")
    assert row["image_source"] == "generate"
    assert row["input_material_ids"] == []
    assert row["image_selection"] is None
    plan = row["card_plan"]
    assert plan["source"] == "pillow"
    assert plan["width"] == 1080 and plan["height"] == 1920
    assert [card["kind"] for card in plan["cards"]] == [
        "cover",
        "customer",
        "summary",
    ]
    assert plan["cards"][1]["title"] == "张三"
    assert plan["cards"][1]["visitCount"] == 1

    task = await env.app.state.data_layer.get(
        "agent_task", row["agent_task_id"], principal.tenant_id, principal.user_id
    )
    assert task["input"]["imageSource"] == "generate"
    assert task["result"]["imageSource"] == "generate"
    assert task["result"]["cardCount"] == 3
    assert task["result"]["imageCount"] == 3
    assert task["result"]["hasStoryboard"] is False
    # Cards use even pacing; sentence-driven storyboard is ignored in card mode.
    assert row["storyboard_plan"] is None

    renderer = env.app.state.video_job_runner.renderer
    spec = renderer.last_spec
    assert spec is not None
    assert len(spec.images) == 3
    assert spec.width == 1080 and spec.height == 1920
    assert spec.image_durations == (3.0, 3.0, 3.0)
    assert spec.duration == 9.0
    assert all(path.name.startswith("card_") for path in spec.images)


async def test_video_duplicate_key_reuses_task_after_redis_record_lost(
    env, create_user, login
) -> None:
    user = await create_user("video_idem")
    headers = _headers(await login("video_idem"))
    image = await _upload(env, headers, filename="a.png", content=PNG, mime="image/png")
    key = "video-dup-1"

    first = await _create_job(env, headers, image_ids=[image], idempotency_key=key)
    assert first.status_code == 202, first.text
    body = first.json()
    await _wait(env)

    # Simulate a lost completion marker: the lock/response record is gone, so
    # the retry passes the Redis guard and must be stopped by the DB constraint.
    await env.app.state.redis.delete(f"idem:{user.id}:{key}")
    replay = await _create_job(env, headers, image_ids=[image], idempotency_key=key)
    assert replay.status_code == 202, replay.text
    assert replay.json()["jobId"] == body["jobId"]
    assert replay.json()["taskId"] == body["taskId"]

    async with env.session_factory() as session:
        tasks = (
            (await session.execute(select(AgentTask).where(AgentTask.user_id == user.id)))
            .scalars()
            .all()
        )
    assert len(tasks) == 1
    assert tasks[0].type == "video"
    assert tasks[0].idempotency_key is not None
    assert len(tasks[0].idempotency_key) == 64


async def test_agent_task_idempotency_key_is_unique(env, create_user) -> None:
    user = await create_user("idem_unique")
    key = "a" * 64
    async with env.session_factory() as session:
        session.add(
            AgentTask(
                tenant_id=user.tenant_id,
                user_id=user.id,
                type="video",
                input={},
                status="queued",
                idempotency_key=key,
            )
        )
        await session.commit()

    async with env.session_factory() as session:
        session.add(
            AgentTask(
                tenant_id=user.tenant_id,
                user_id=user.id,
                type="video",
                input={},
                status="queued",
                idempotency_key=key,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
