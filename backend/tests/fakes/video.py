"""Test doubles for the video renderer."""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.agents.video.renderer import ProgressCallback, RenderResult, RenderSpec


class FakeVideoRenderer:
    def __init__(
        self,
        *,
        size: tuple[int, int] = (1280, 720),
        audio_duration: float = 10.0,
        steps: tuple[int, ...] = (10, 40, 70, 99),
        fail: Exception | None = None,
        gate: asyncio.Event | None = None,
    ) -> None:
        self.size = size
        self.audio_duration = audio_duration
        self.steps = steps
        self.fail = fail
        self.gate = gate
        self.progress_done = asyncio.Event()
        self.last_spec: RenderSpec | None = None
        self.last_subtitle_text: str | None = None
        self.last_audio_size: int | None = None

    @property
    def available(self) -> bool:
        return True

    async def probe_image(self, path: Path) -> tuple[int, int]:
        return self.size

    async def probe_audio_duration(self, path: Path) -> float:
        return self.audio_duration

    async def render(self, spec: RenderSpec, on_progress: ProgressCallback) -> RenderResult:
        self.last_spec = spec
        self.last_subtitle_text = (
            spec.subtitles.read_text(encoding="utf-8") if spec.subtitles is not None else None
        )
        self.last_audio_size = (
            spec.audio.stat().st_size if spec.audio is not None and spec.audio.is_file() else None
        )
        for percent in self.steps:
            await on_progress(percent)
        self.progress_done.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.fail is not None:
            raise self.fail
        spec.output.parent.mkdir(parents=True, exist_ok=True)
        spec.output.write_bytes(b"fake-mp4")
        return RenderResult(
            width=spec.width,
            height=spec.height,
            duration=spec.duration,
            has_audio=spec.has_audio,
        )
