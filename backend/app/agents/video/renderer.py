"""Video renderer abstraction and ffmpeg implementation."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int], Awaitable[None]]


class VideoRenderError(Exception):
    """Renderer failure with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class RenderSpec:
    images: tuple[Path, ...]
    audio: Path | None
    output: Path
    width: int
    height: int
    duration: float
    image_durations: tuple[float, ...]
    has_audio: bool
    fps: int
    crf: int
    preset: str
    subtitles: Path | None = None


@dataclass(frozen=True)
class RenderResult:
    width: int
    height: int
    duration: float
    has_audio: bool


class VideoRenderer(Protocol):
    @property
    def available(self) -> bool: ...

    async def probe_image(self, path: Path) -> tuple[int, int]: ...

    async def probe_audio_duration(self, path: Path) -> float: ...

    async def render(self, spec: RenderSpec, on_progress: ProgressCallback) -> RenderResult: ...


def even_dimensions(width: int, height: int, max_edge: int) -> tuple[int, int]:
    """Scale down the longest edge and round both dimensions down to even numbers."""
    if width <= 0 or height <= 0:
        raise VideoRenderError("video_invalid_media", "Image has invalid dimensions")
    longest = max(width, height)
    if longest > max_edge:
        scale = max_edge / longest
        width = max(2, int(width * scale))
        height = max(2, int(height * scale))
    width -= width % 2
    height -= height % 2
    return max(width, 2), max(height, 2)


def plan_image_durations(
    image_count: int,
    audio_duration: float | None,
    default_seconds: float,
) -> tuple[float, ...]:
    """Split the target duration evenly, giving the last image any rounding remainder."""
    if image_count < 1:
        raise VideoRenderError("video_invalid_media", "At least one image is required")
    if audio_duration is None:
        if default_seconds <= 0:
            raise VideoRenderError("video_invalid_media", "Invalid default duration")
        return tuple(default_seconds for _ in range(image_count))
    if not math.isfinite(audio_duration) or audio_duration <= 0:
        raise VideoRenderError("video_invalid_media", "Audio duration is invalid")
    base = audio_duration / image_count
    durations = [base] * (image_count - 1)
    durations.append(audio_duration - base * (image_count - 1))
    return tuple(durations)


def parse_ffmpeg_progress(line: str, total_seconds: float) -> int | None:
    """Translate one ``-progress`` line into a 0-99 percentage."""
    marker = line.strip()
    if marker == "progress=end":
        return 100
    if not marker.startswith(("out_time_us=", "out_time_ms=")):
        return None
    raw = marker.split("=", 1)[1].strip()
    try:
        microseconds = int(raw)
    except ValueError:
        return None
    if microseconds < 0 or total_seconds <= 0:
        return None
    seconds = microseconds / 1_000_000
    return max(0, min(99, int(seconds / total_seconds * 100)))


def build_ffmpeg_args(
    spec: RenderSpec,
    *,
    ffmpeg_path: str,
) -> list[str]:
    """Build the ffmpeg argv. All file paths are separate argv entries."""
    args: list[str] = [
        ffmpeg_path,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
    ]
    for image, duration in zip(spec.images, spec.image_durations, strict=True):
        args.extend(
            [
                "-loop",
                "1",
                "-framerate",
                str(spec.fps),
                "-t",
                f"{duration:.3f}",
                "-i",
                str(image),
            ]
        )
    if spec.audio is not None:
        args.extend(["-i", str(spec.audio)])
    else:
        args.extend(
            [
                "-f",
                "lavfi",
                "-t",
                f"{spec.duration:.3f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=44100",
            ]
        )

    filters: list[str] = []
    for index in range(len(spec.images)):
        filters.append(
            f"[{index}:v]scale={spec.width}:{spec.height}:"
            "force_original_aspect_ratio=decrease,"
            f"pad={spec.width}:{spec.height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,fps={spec.fps},format=yuv420p[v{index}]"
        )
    if len(spec.images) > 1:
        concat_inputs = "".join(f"[v{index}]" for index in range(len(spec.images)))
        filters.append(f"{concat_inputs}concat=n={len(spec.images)}:v=1:a=0[v]")
        video_map = "[v]"
    else:
        video_map = "[v0]"
    if spec.subtitles is not None:
        # Relative name: render() runs ffmpeg with cwd=output.parent.
        filters.append(f"{video_map}ass={spec.subtitles.name}[vsub]")
        video_map = "[vsub]"

    audio_index = len(spec.images)
    args.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            video_map,
            "-map",
            f"{audio_index}:a:0",
            "-t",
            f"{spec.duration:.3f}",
            "-r",
            str(spec.fps),
            "-c:v",
            "libx264",
            "-preset",
            spec.preset,
            "-crf",
            str(spec.crf),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            "-progress",
            "pipe:1",
            "-nostats",
            str(spec.output),
        ]
    )
    return args


class FfmpegVideoRenderer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ffmpeg_path = settings.ffmpeg_path
        self.ffprobe_path = settings.ffprobe_path

    @property
    def available(self) -> bool:
        return _command_exists(self.ffmpeg_path) and _command_exists(self.ffprobe_path)

    async def probe_image(self, path: Path) -> tuple[int, int]:
        payload = await self._run_ffprobe(
            [
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,side_data_list:stream_tags=rotate",
                "-of",
                "json",
                str(path),
            ]
        )
        try:
            stream = payload["streams"][0]
            width = int(stream["width"])
            height = int(stream["height"])
            rotation = _rotation_degrees(stream)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise VideoRenderError(
                "video_invalid_media", "Unable to read image dimensions"
            ) from exc
        if rotation % 180 == 90:
            width, height = height, width
        if width <= 0 or height <= 0:
            raise VideoRenderError("video_invalid_media", "Image has invalid dimensions")
        return width, height

    async def probe_audio_duration(self, path: Path) -> float:
        payload = await self._run_ffprobe(
            [
                "-select_streams",
                "a:0",
                "-show_entries",
                "format=duration:stream=duration",
                "-of",
                "json",
                str(path),
            ]
        )
        candidates: list[Any] = []
        fmt = payload.get("format")
        if isinstance(fmt, dict):
            candidates.append(fmt.get("duration"))
        streams = payload.get("streams")
        if isinstance(streams, list) and streams:
            first = streams[0]
            if isinstance(first, dict):
                candidates.append(first.get("duration"))
        for value in candidates:
            try:
                duration = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(duration) and duration > 0:
                return duration
        raise VideoRenderError("video_invalid_media", "Unable to read audio duration")

    async def render(self, spec: RenderSpec, on_progress: ProgressCallback) -> RenderResult:
        if not self.available:
            raise VideoRenderError(
                "video_renderer_unavailable", "ffmpeg or ffprobe is not available"
            )
        args = build_ffmpeg_args(spec, ffmpeg_path=self.ffmpeg_path)
        process = await asyncio.create_subprocess_exec(
            *args,
            cwd=str(spec.output.parent),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        if process.stdout is None or process.stderr is None:
            raise VideoRenderError("video_render_failed", "Unable to capture ffmpeg output")
        stdout = process.stdout
        stderr = process.stderr

        stderr_tail: list[str] = []

        async def _read_stdout() -> None:
            async for raw in stdout:
                line = raw.decode("utf-8", errors="replace")
                percent = parse_ffmpeg_progress(line, spec.duration)
                if percent is not None:
                    await on_progress(percent)

        async def _read_stderr() -> None:
            async for raw in stderr:
                text = raw.decode("utf-8", errors="replace").strip()
                if text:
                    stderr_tail.append(text)
                    if len(stderr_tail) > 20:
                        del stderr_tail[0]

        stdout_task = asyncio.create_task(_read_stdout())
        stderr_task = asyncio.create_task(_read_stderr())
        try:
            try:
                await asyncio.wait_for(
                    process.wait(), timeout=self.settings.video_render_timeout_seconds
                )
            except TimeoutError as exc:
                process.kill()
                await process.wait()
                raise VideoRenderError(
                    "video_render_timeout",
                    f"Video rendering exceeded {self.settings.video_render_timeout_seconds:.0f}s",
                ) from exc
            except asyncio.CancelledError:
                process.kill()
                await process.wait()
                raise
        finally:
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

        if process.returncode != 0:
            detail = " | ".join(stderr_tail[-3:]) or "ffmpeg exited with an error"
            raise VideoRenderError("video_render_failed", _sanitize(detail))
        if not spec.output.is_file():
            raise VideoRenderError("video_render_failed", "ffmpeg produced no output file")
        await on_progress(99)
        return RenderResult(
            width=spec.width,
            height=spec.height,
            duration=spec.duration,
            has_audio=spec.has_audio,
        )

    async def _run_ffprobe(self, extra: list[str]) -> dict[str, Any]:
        if not self.available:
            raise VideoRenderError(
                "video_renderer_unavailable", "ffmpeg or ffprobe is not available"
            )
        args = [self.ffprobe_path, "-v", "error", *extra]
        process = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        if process.returncode != 0:
            raise VideoRenderError(
                "video_invalid_media", _sanitize(stderr.decode("utf-8", errors="replace"))
            )
        try:
            parsed = json.loads(stdout.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise VideoRenderError("video_invalid_media", "ffprobe returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise VideoRenderError("video_invalid_media", "ffprobe returned an unexpected payload")
        return parsed


class MockVideoRenderer:
    """Deterministic renderer for local demos and tests (no ffmpeg needed)."""

    @property
    def available(self) -> bool:
        return True

    async def probe_image(self, path: Path) -> tuple[int, int]:
        return (1280, 720)

    async def probe_audio_duration(self, path: Path) -> float:
        return 10.0

    async def render(self, spec: RenderSpec, on_progress: ProgressCallback) -> RenderResult:
        for percent in (10, 40, 70, 99):
            await on_progress(percent)
            await asyncio.sleep(0)
        spec.output.parent.mkdir(parents=True, exist_ok=True)
        spec.output.write_bytes(b"mock-mp4")
        return RenderResult(
            width=spec.width,
            height=spec.height,
            duration=spec.duration,
            has_audio=spec.has_audio,
        )


def build_video_renderer(settings: Settings) -> VideoRenderer:
    if settings.video_renderer == "mock":
        return MockVideoRenderer()
    return FfmpegVideoRenderer(settings)


def _command_exists(command: str) -> bool:
    path = Path(command)
    if path.is_absolute() or any(sep in command for sep in ("/", "\\")):
        return path.is_file()
    return shutil.which(command) is not None


def _rotation_degrees(stream: dict[str, Any]) -> int:
    side_data = stream.get("side_data_list")
    if isinstance(side_data, list):
        for item in side_data:
            if not isinstance(item, dict) or "rotation" not in item:
                continue
            try:
                return round(float(item["rotation"]))
            except (TypeError, ValueError):
                continue
    tags = stream.get("tags")
    if isinstance(tags, dict):
        try:
            return round(float(tags.get("rotate", 0)))
        except (TypeError, ValueError):
            return 0
    return 0


def _sanitize(text: str) -> str:
    cleaned = text.strip()
    return cleaned[:500] if cleaned else "Video rendering failed"
