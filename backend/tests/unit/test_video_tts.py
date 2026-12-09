"""Unit tests for TTS providers and script prompts."""

from __future__ import annotations

import asyncio
import json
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
from app.agents.video.types import SpeechBoundary
from app.core.config import Settings


async def test_mock_tts_writes_readable_silence(tmp_path: Path) -> None:
    path = tmp_path / "voice.wav"
    provider = MockTTSProvider()

    boundaries = await provider.synthesize("这是一段测试脚本。第二句！", path)

    assert provider.last_text == "这是一段测试脚本。第二句！"
    assert path.is_file() and path.stat().st_size > 0
    with wave.open(str(path), "rb") as handle:
        assert handle.getframerate() == 24_000
        assert handle.getnchannels() == 1
        assert handle.getnframes() > 0
    assert [boundary.text for boundary in boundaries] == [
        "这是一段测试脚本。",
        "第二句！",
    ]
    assert boundaries[0].start == 0.0
    expected_duration = max(1.0, min(60.0, len("这是一段测试脚本。第二句！") * 0.18))
    assert boundaries[-1].end == pytest.approx(expected_duration)


class _FakeCommunicate:
    calls: ClassVar[list[tuple[str, str, str, str]]] = []
    metadata: ClassVar[list[dict[str, object]]] = []

    def __init__(self, text: str, voice: str, *, rate: str, boundary: str) -> None:
        _FakeCommunicate.calls.append((text, voice, rate, boundary))

    async def save(self, path: str, metadata_path: str | None = None) -> None:
        await asyncio.to_thread(Path(path).write_bytes, b"fake-mp3")
        if metadata_path is not None:
            lines = [json.dumps(item) for item in _FakeCommunicate.metadata]
            await asyncio.to_thread(
                Path(metadata_path).write_text, "\n".join(lines), encoding="utf-8"
            )


async def test_edge_tts_passes_voice_and_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _FakeCommunicate.calls = []
    _FakeCommunicate.metadata = []
    fake_module = types.SimpleNamespace(Communicate=_FakeCommunicate)
    monkeypatch.setattr(tts_module, "_load_edge_tts", lambda: fake_module)
    path = tmp_path / "voice.mp3"
    provider = EdgeTTSProvider(voice="zh-CN-XiaoxiaoNeural", rate="+10%", timeout_seconds=5)

    boundaries = await provider.synthesize("你好", path)

    assert path.read_bytes() == b"fake-mp3"
    assert _FakeCommunicate.calls == [("你好", "zh-CN-XiaoxiaoNeural", "+10%", "WordBoundary")]
    assert boundaries == []


async def test_edge_tts_uses_per_job_voice_and_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _FakeCommunicate.calls = []
    _FakeCommunicate.metadata = []
    fake_module = types.SimpleNamespace(Communicate=_FakeCommunicate)
    monkeypatch.setattr(tts_module, "_load_edge_tts", lambda: fake_module)
    provider = EdgeTTSProvider(voice="zh-CN-XiaoxiaoNeural", rate="+0%", timeout_seconds=5)

    await provider.synthesize(
        "你好",
        tmp_path / "voice.mp3",
        voice="zh-CN-YunxiNeural",
        rate="+20%",
    )

    assert _FakeCommunicate.calls == [("你好", "zh-CN-YunxiNeural", "+20%", "WordBoundary")]


async def test_mock_tts_records_per_job_voice_and_rate(tmp_path: Path) -> None:
    provider = MockTTSProvider()

    await provider.synthesize(
        "你好",
        tmp_path / "voice.wav",
        voice="zh-CN-YunjianNeural",
        rate="-10%",
    )

    assert provider.last_voice == "zh-CN-YunjianNeural"
    assert provider.last_rate == "-10%"


async def test_edge_tts_parses_sentence_boundary_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _FakeCommunicate.calls = []
    _FakeCommunicate.metadata = [
        {"type": "audio", "data": "ignored"},
        {"type": "SentenceBoundary", "offset": 1_000_000, "duration": 13_000_000, "text": "你好。"},
        {"type": "SentenceBoundary", "offset": 14_500_000, "duration": 5_500_000, "text": "世界！"},
        {"type": "SentenceBoundary", "offset": 20_000_000, "duration": 0, "text": "零时长"},
        {"type": "SentenceBoundary", "offset": 21_000_000, "duration": 1_000_000},
        {"type": "bad-json"},
        {"not": "a boundary"},
    ]
    fake_module = types.SimpleNamespace(Communicate=_FakeCommunicate)
    monkeypatch.setattr(tts_module, "_load_edge_tts", lambda: fake_module)
    provider = EdgeTTSProvider(voice="zh-CN-XiaoxiaoNeural", rate="+0%", timeout_seconds=5)

    boundaries = await provider.synthesize("你好。世界！", tmp_path / "voice.mp3")

    assert boundaries == [
        SpeechBoundary(start=0.1, end=1.4, text="你好。", kind="sentence"),
        SpeechBoundary(start=1.45, end=2.0, text="世界！", kind="sentence"),
    ]


async def test_edge_tts_parses_word_boundary_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _FakeCommunicate.calls = []
    _FakeCommunicate.metadata = [
        {"type": "WordBoundary", "offset": 1_000_000, "duration": 2_000_000, "text": "你好"},
        {"type": "WordBoundary", "offset": 3_500_000, "duration": 1_500_000, "text": "世界"},
    ]
    fake_module = types.SimpleNamespace(Communicate=_FakeCommunicate)
    monkeypatch.setattr(tts_module, "_load_edge_tts", lambda: fake_module)
    provider = EdgeTTSProvider(voice="zh-CN-XiaoxiaoNeural", rate="+0%", timeout_seconds=5)

    boundaries = await provider.synthesize("你好世界", tmp_path / "voice.mp3")

    assert boundaries == [
        SpeechBoundary(start=0.1, end=0.3, text="你好", kind="word"),
        SpeechBoundary(start=0.35, end=0.5, text="世界", kind="word"),
    ]


async def test_edge_tts_returns_empty_boundaries_without_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _NoMetadataCommunicate:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def save(self, path: str, metadata_path: str | None = None) -> None:
            await asyncio.to_thread(Path(path).write_bytes, b"fake-mp3")

    fake_module = types.SimpleNamespace(Communicate=_NoMetadataCommunicate)
    monkeypatch.setattr(tts_module, "_load_edge_tts", lambda: fake_module)
    provider = EdgeTTSProvider(voice="zh-CN-XiaoxiaoNeural", rate="+0%", timeout_seconds=5)

    assert await provider.synthesize("你好", tmp_path / "voice.mp3") == []


class _SlowCommunicate:
    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    async def save(self, path: str, metadata_path: str | None = None) -> None:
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

    async def save(self, path: str, metadata_path: str | None = None) -> None:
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
