"""Unit tests for TTS providers and script prompts."""

from __future__ import annotations

import asyncio
import types
import wave
from pathlib import Path
from typing import ClassVar

import pytest

from app.agents.video import tts as tts_module
from app.agents.video.prompts import build_script_messages
from app.agents.video.tts import (
    EdgeTTSProvider,
    MockTTSProvider,
    TTSError,
    build_tts_provider,
)
from app.core.config import Settings


async def test_mock_tts_writes_readable_silence(tmp_path: Path) -> None:
    path = tmp_path / "voice.wav"
    provider = MockTTSProvider()

    await provider.synthesize("这是一段测试脚本。", path)

    assert provider.last_text == "这是一段测试脚本。"
    assert path.is_file() and path.stat().st_size > 0
    with wave.open(str(path), "rb") as handle:
        assert handle.getframerate() == 24_000
        assert handle.getnchannels() == 1
        assert handle.getnframes() > 0


class _FakeCommunicate:
    calls: ClassVar[list[tuple[str, str, str]]] = []

    def __init__(self, text: str, voice: str, *, rate: str) -> None:
        self._path: str | None = None
        _FakeCommunicate.calls.append((text, voice, rate))

    async def save(self, path: str) -> None:
        await asyncio.to_thread(Path(path).write_bytes, b"fake-mp3")


async def test_edge_tts_passes_voice_and_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _FakeCommunicate.calls = []
    fake_module = types.SimpleNamespace(Communicate=_FakeCommunicate)
    monkeypatch.setattr(tts_module, "_load_edge_tts", lambda: fake_module)
    path = tmp_path / "voice.mp3"
    provider = EdgeTTSProvider(voice="zh-CN-XiaoxiaoNeural", rate="+10%", timeout_seconds=5)

    await provider.synthesize("你好", path)

    assert path.read_bytes() == b"fake-mp3"
    assert _FakeCommunicate.calls == [("你好", "zh-CN-XiaoxiaoNeural", "+10%")]


class _SlowCommunicate:
    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    async def save(self, path: str) -> None:
        await asyncio.sleep(1)


async def test_edge_tts_timeout_maps_to_tts_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_module = types.SimpleNamespace(Communicate=_SlowCommunicate)
    monkeypatch.setattr(tts_module, "_load_edge_tts", lambda: fake_module)
    provider = EdgeTTSProvider(voice="zh-CN-XiaoxiaoNeural", rate="+0%", timeout_seconds=0.01)

    with pytest.raises(TTSError) as exc_info:
        await provider.synthesize("你好", tmp_path / "voice.mp3")

    assert exc_info.value.code == "video_tts_failed"
    assert "超时" in exc_info.value.message


class _EmptyCommunicate:
    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    async def save(self, path: str) -> None:
        await asyncio.to_thread(Path(path).write_bytes, b"")


async def test_edge_tts_rejects_empty_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_module = types.SimpleNamespace(Communicate=_EmptyCommunicate)
    monkeypatch.setattr(tts_module, "_load_edge_tts", lambda: fake_module)
    provider = EdgeTTSProvider(voice="zh-CN-XiaoxiaoNeural", rate="+0%", timeout_seconds=5)

    with pytest.raises(TTSError):
        await provider.synthesize("你好", tmp_path / "voice.mp3")


def test_build_tts_provider_switches_on_settings() -> None:
    assert build_tts_provider(Settings(video_tts_provider="none")) is None
    mock = build_tts_provider(Settings(video_tts_provider="mock"))
    assert isinstance(mock, MockTTSProvider)
    edge = build_tts_provider(
        Settings(
            video_tts_provider="edge",
            video_tts_voice="zh-CN-YunxiNeural",
            video_tts_rate="+5%",
        )
    )
    assert isinstance(edge, EdgeTTSProvider)
    assert edge.voice == "zh-CN-YunxiNeural"
    assert edge.rate == "+5%"


def test_script_prompt_mentions_tts() -> None:
    messages = build_script_messages(
        "主题",
        image_count=1,
        has_audio=False,
        duration_seconds=3,
        tts=True,
    )
    assert "合成为配音" in messages[1].content
