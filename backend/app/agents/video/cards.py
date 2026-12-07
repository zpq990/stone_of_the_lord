"""Pillow-rendered data cards for sales-data videos.

Cards are generated from the orchestration snapshot (customers + visits) and
used as the video frames. Only non-sensitive fields are drawn: phone numbers,
WeChat ids, e-mail addresses and street addresses never reach a card.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from app.agents.video.renderer import VideoRenderError

CARD_SOURCE: Literal["pillow"] = "pillow"
CARD_WIDTH = 1080
CARD_HEIGHT = 1920

CardKind = Literal["cover", "customer", "summary"]

_BACKGROUND_TOP = "#070B16"
_BACKGROUND_BOTTOM = "#14213B"
_TEXT_PRIMARY = "#F8FAFC"
_TEXT_SECONDARY = "#94A3B8"
_TEXT_MUTED = "#64748B"
_ACCENT = "#38BDF8"
_ACCENT_SOFT = "#BAE6FD"
_WARM = "#FBBF24"
_PANEL_FILL = "#16233A"
_PANEL_BORDER = "#243550"
_TAG_FILL = "#1E3A5F"
_DIVIDER = "#243550"

_FONT_CANDIDATES: tuple[Path, ...] = (
    Path("C:/Windows/Fonts/msyhbd.ttc"),
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
    Path("C:/Windows/Fonts/simsun.ttc"),
    Path("/System/Library/Fonts/PingFang.ttc"),
    Path("/System/Library/Fonts/STHeiti Medium.ttc"),
    Path("/Library/Fonts/Arial Unicode.ttf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
    Path("/usr/share/fonts/truetype/arphic/uming.ttc"),
)


@dataclass(frozen=True)
class CoverCard:
    heading: str
    subtitle: str
    date_text: str
    customer_count: int
    visit_count: int


@dataclass(frozen=True)
class CustomerCard:
    customer_id: str
    name: str
    company: str | None = None
    role: str | None = None
    tags: tuple[str, ...] = ()
    visit_count: int = 0
    last_visit: str | None = None
    last_result: str | None = None
    last_excerpt: str | None = None


@dataclass(frozen=True)
class SummaryCard:
    heading: str
    date_text: str
    customer_count: int
    visit_count: int
    results: tuple[tuple[str, int], ...] = ()


CardSlide = CoverCard | CustomerCard | SummaryCard


@dataclass(frozen=True)
class CardPlan:
    slides: tuple[CardSlide, ...]
    truncated: bool = False


def resolve_font_path(explicit: Path | None = None) -> Path:
    """Return a CJK-capable font, preferring an explicit configuration."""
    if explicit is not None:
        if explicit.is_file():
            return explicit
        raise VideoRenderError(
            "video_card_font_missing",
            f"中文字体不存在：{explicit}；请设置 STONE_VIDEO_CARD_FONT_PATH",
        )
    for candidate in _FONT_CANDIDATES:
        if candidate.is_file():
            return candidate
    raise VideoRenderError(
        "video_card_font_missing",
        "未找到可用的中文字体；请设置 STONE_VIDEO_CARD_FONT_PATH 指向 .ttf/.ttc 文件",
    )


def build_card_plan(
    snapshot: dict[str, Any],
    *,
    brief: str,
    max_cards: int,
    today: date,
) -> CardPlan:
    """Build cover/customer/summary slides from an orchestration snapshot."""
    customers = _customers(snapshot.get("customers"))
    visits = _visits(snapshot.get("visits"))
    capacity = max(0, int(max_cards))
    if capacity <= 0:
        return CardPlan(())

    grouped = _group_visits(visits)
    selected = customers[: max(0, capacity - 2)] if capacity >= 3 else []
    truncated = bool(snapshot.get("truncated")) or len(selected) < len(customers)

    slides: list[CardSlide] = []
    heading = _clean(brief) or "客户回访回顾"
    subtitle = f"{len(customers)} 位客户 · {len(visits)} 条拜访记录"
    date_text = _date_text(today)
    slides.append(
        CoverCard(
            heading=_clip(heading, 80),
            subtitle=subtitle,
            date_text=date_text,
            customer_count=len(customers),
            visit_count=len(visits),
        )
    )

    for customer in selected:
        rows = grouped.get(customer["id"], [])
        latest = rows[0] if rows else None
        slides.append(
            CustomerCard(
                customer_id=customer["id"],
                name=customer["name"] or "未命名客户",
                company=customer["company"],
                role=customer["role"],
                tags=customer["tags"],
                visit_count=customer["visit_count"],
                last_visit=_clean((latest or {}).get("visitedAt"))[:10] or None,
                last_result=_clean((latest or {}).get("result")) or None,
                last_excerpt=_clean((latest or {}).get("excerpt")) or None,
            )
        )

    if capacity >= 2:
        slides.append(
            SummaryCard(
                heading="本次回访汇总",
                date_text=date_text,
                customer_count=len(customers),
                visit_count=len(visits),
                results=_result_breakdown(visits),
            )
        )
    return CardPlan(tuple(slides[:capacity]), truncated=truncated)


def build_card_plan_payload(
    plan: CardPlan,
    *,
    width: int,
    height: int,
) -> dict[str, Any]:
    cards: list[dict[str, Any]] = []
    for index, slide in enumerate(plan.slides):
        if isinstance(slide, CoverCard):
            cards.append({"index": index, "kind": "cover", "title": _clip(slide.heading, 60)})
        elif isinstance(slide, CustomerCard):
            cards.append(
                {
                    "index": index,
                    "kind": "customer",
                    "title": slide.name,
                    "customerId": slide.customer_id,
                    "visitCount": slide.visit_count,
                }
            )
        else:
            cards.append({"index": index, "kind": "summary", "title": slide.heading})
    return {
        "source": CARD_SOURCE,
        "truncated": plan.truncated,
        "width": width,
        "height": height,
        "cards": cards,
    }


def write_cards(
    slides: Sequence[CardSlide],
    target_dir: Path,
    *,
    width: int,
    height: int,
    font_path: Path | None = None,
) -> list[Path]:
    """Render every slide to PNG files inside ``target_dir``."""
    if not slides:
        raise VideoRenderError("video_cards_empty", "没有可用于生成卡片的客户数据")
    resolved_font = resolve_font_path(font_path)
    safe_width = max(2, width - width % 2)
    safe_height = max(2, height - height % 2)
    target_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for index, slide in enumerate(slides):
        path = target_dir / f"card_{index:02d}.png"
        try:
            render_slide(
                slide,
                path,
                width=safe_width,
                height=safe_height,
                font_path=resolved_font,
                page=index + 1,
                total=len(slides),
            )
        except VideoRenderError:
            raise
        except OSError as exc:
            raise VideoRenderError("video_cards_failed", "生成数据卡片失败") from exc
        paths.append(path)
    return paths


def render_slide(
    slide: CardSlide,
    path: Path,
    *,
    width: int,
    height: int,
    font_path: Path,
    page: int,
    total: int,
) -> None:
    canvas = _background(width, height)
    draw = ImageDraw.Draw(canvas)
    scale = width / CARD_WIDTH
    if isinstance(slide, CoverCard):
        _draw_cover(draw, slide, width, scale, font_path, page, total)
    elif isinstance(slide, CustomerCard):
        _draw_customer(draw, slide, width, scale, font_path, page, total)
    else:
        _draw_summary(draw, slide, width, scale, font_path, page, total)
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(path, format="PNG", compress_level=6)


def _draw_cover(
    draw: ImageDraw.ImageDraw,
    slide: CoverCard,
    width: int,
    scale: float,
    font_path: Path,
    page: int,
    total: int,
) -> None:
    margin = _px(88, scale)
    max_width = width - margin * 2
    label_font = _load_font(font_path, _px(30, scale))
    heading_font = _load_font(font_path, _px(86, scale))
    subtitle_font = _load_font(font_path, _px(38, scale))
    stat_font = _load_font(font_path, _px(128, scale))
    caption_font = _load_font(font_path, _px(30, scale))

    draw.text(
        (margin, _px(150, scale)),
        "CUSTOMER INSIGHT · 客户回顾",
        font=label_font,
        fill=_ACCENT,
    )
    draw.rectangle(
        [margin, _px(205, scale), margin + _px(120, scale), _px(211, scale)],
        fill=_ACCENT,
    )

    heading_y = _px(300, scale)
    lines = _wrap(draw, slide.heading, heading_font, max_width, max_lines=4)
    heading_y = _draw_lines(
        draw,
        margin,
        heading_y,
        lines,
        heading_font,
        _TEXT_PRIMARY,
        line_height=_px(108, scale),
    )

    draw.text(
        (margin, heading_y + _px(28, scale)),
        slide.subtitle,
        font=subtitle_font,
        fill=_TEXT_SECONDARY,
    )

    stats = (
        (str(slide.customer_count), "位客户"),
        (str(slide.visit_count), "条拜访"),
    )
    divider_y = max(_px(760, scale), heading_y + _px(108, scale))
    draw.rectangle(
        [margin, divider_y, width - margin, divider_y + _px(2, scale)],
        fill=_DIVIDER,
    )
    stat_y = max(_px(880, scale), divider_y + _px(120, scale))
    column = max_width // 2
    for index, (value, label) in enumerate(stats):
        x = margin + column * index
        draw.text((x, stat_y), value, font=stat_font, fill=_TEXT_PRIMARY)
        draw.text(
            (x, stat_y + _px(160, scale)),
            label,
            font=caption_font,
            fill=_TEXT_SECONDARY,
        )

    _draw_footer(
        draw,
        width,
        scale,
        caption_font,
        page=page,
        total=total,
        left=f"{slide.date_text} · 数据卡片",
    )


def _draw_customer(
    draw: ImageDraw.ImageDraw,
    slide: CustomerCard,
    width: int,
    scale: float,
    font_path: Path,
    page: int,
    total: int,
) -> None:
    margin = _px(88, scale)
    max_width = width - margin * 2
    label_font = _load_font(font_path, _px(28, scale))
    name_font = _load_font(font_path, _px(82, scale))
    meta_font = _load_font(font_path, _px(38, scale))
    tag_font = _load_font(font_path, _px(28, scale))
    section_font = _load_font(font_path, _px(30, scale))
    body_font = _load_font(font_path, _px(38, scale))
    big_font = _load_font(font_path, _px(96, scale))

    draw.text((margin, _px(140, scale)), f"客户卡片 · {page:02d}", font=label_font, fill=_ACCENT)
    draw.rectangle(
        [margin, _px(188, scale), margin + _px(120, scale), _px(194, scale)],
        fill=_ACCENT,
    )

    name_lines = _wrap(draw, slide.name, name_font, max_width, max_lines=2)
    y = _draw_lines(
        draw,
        margin,
        _px(250, scale),
        name_lines,
        name_font,
        _TEXT_PRIMARY,
        line_height=_px(100, scale),
    )

    meta = " · ".join(part for part in (slide.company, slide.role) if part)
    if meta:
        meta_lines = _wrap(draw, meta, meta_font, max_width, max_lines=2)
        y = _draw_lines(
            draw,
            margin,
            y + _px(8, scale),
            meta_lines,
            meta_font,
            _TEXT_SECONDARY,
            line_height=_px(54, scale),
        )

    if slide.tags:
        y = _draw_pills(
            draw,
            margin,
            y + _px(22, scale),
            slide.tags,
            tag_font,
            scale=scale,
            max_width=max_width,
            fill=_TAG_FILL,
            text_fill=_ACCENT_SOFT,
        )

    divider_y = max(y + _px(42, scale), _px(610, scale))
    draw.rectangle([margin, divider_y, width - margin, divider_y + _px(2, scale)], fill=_DIVIDER)

    draw.text(
        (margin, divider_y + _px(38, scale)),
        "最近拜访",
        font=section_font,
        fill=_ACCENT,
    )
    visit_meta = " · ".join(part for part in (slide.last_visit, slide.last_result) if part)
    draw.text(
        (margin, divider_y + _px(88, scale)),
        visit_meta or "暂无拜访记录",
        font=body_font,
        fill=_TEXT_SECONDARY,
    )

    panel_top = divider_y + _px(150, scale)
    panel_box = [margin, panel_top, width - margin, panel_top + _px(440, scale)]
    draw.rounded_rectangle(
        panel_box,
        radius=_px(28, scale),
        fill=_PANEL_FILL,
        outline=_PANEL_BORDER,
        width=_px(2, scale),
    )
    excerpt = slide.last_excerpt or "还没有记录拜访内容。"
    excerpt_lines = _wrap(
        draw,
        excerpt,
        body_font,
        max_width - _px(76, scale),
        max_lines=6,
    )
    _draw_lines(
        draw,
        margin + _px(38, scale),
        panel_top + _px(40, scale),
        excerpt_lines,
        body_font,
        _TEXT_PRIMARY,
        line_height=_px(58, scale),
    )

    count_y = panel_top + _px(510, scale)
    draw.text(
        (margin, count_y),
        "累计拜访",
        font=section_font,
        fill=_TEXT_SECONDARY,
    )
    draw.text(
        (margin, count_y + _px(44, scale)),
        f"{slide.visit_count} 次",
        font=big_font,
        fill=_WARM,
    )

    _draw_footer(
        draw,
        width,
        scale,
        label_font,
        page=page,
        total=total,
        left="STONE AGENT · 客户资料",
    )


def _draw_summary(
    draw: ImageDraw.ImageDraw,
    slide: SummaryCard,
    width: int,
    scale: float,
    font_path: Path,
    page: int,
    total: int,
) -> None:
    margin = _px(88, scale)
    max_width = width - margin * 2
    label_font = _load_font(font_path, _px(30, scale))
    heading_font = _load_font(font_path, _px(76, scale))
    number_font = _load_font(font_path, _px(120, scale))
    caption_font = _load_font(font_path, _px(30, scale))
    row_font = _load_font(font_path, _px(38, scale))
    small_font = _load_font(font_path, _px(30, scale))

    draw.text((margin, _px(150, scale)), "SUMMARY · 本次汇总", font=label_font, fill=_ACCENT)
    draw.rectangle(
        [margin, _px(205, scale), margin + _px(120, scale), _px(211, scale)],
        fill=_ACCENT,
    )
    draw.text((margin, _px(300, scale)), slide.heading, font=heading_font, fill=_TEXT_PRIMARY)

    cards = (
        (str(slide.customer_count), "位客户"),
        (str(slide.visit_count), "条拜访"),
    )
    card_width = (max_width - _px(32, scale)) // 2
    card_top = _px(500, scale)
    card_height = _px(320, scale)
    for index, (value, label) in enumerate(cards):
        left = margin + index * (card_width + _px(32, scale))
        draw.rounded_rectangle(
            [left, card_top, left + card_width, card_top + card_height],
            radius=_px(28, scale),
            fill=_PANEL_FILL,
            outline=_PANEL_BORDER,
            width=_px(2, scale),
        )
        draw.text(
            (left + _px(38, scale), card_top + _px(46, scale)),
            value,
            font=number_font,
            fill=_ACCENT,
        )
        draw.text(
            (left + _px(40, scale), card_top + card_height - _px(80, scale)),
            label,
            font=caption_font,
            fill=_TEXT_SECONDARY,
        )

    draw.text((margin, _px(940, scale)), "拜访结果", font=label_font, fill=_ACCENT)
    results = slide.results
    if not results:
        draw.text(
            (margin, _px(1020, scale)),
            "拜访记录暂未填写结果。",
            font=small_font,
            fill=_TEXT_MUTED,
        )
    else:
        row_y = _px(1010, scale)
        for label, count in results:
            draw.text((margin, row_y), label, font=row_font, fill=_TEXT_PRIMARY)
            value = f"{count} 次"
            value_width = draw.textlength(value, font=row_font)
            draw.text(
                (width - margin - value_width, row_y),
                value,
                font=row_font,
                fill=_TEXT_SECONDARY,
            )
            draw.rectangle(
                [margin, row_y + _px(66, scale), width - margin, row_y + _px(68, scale)],
                fill=_DIVIDER,
            )
            row_y += _px(92, scale)

    _draw_footer(
        draw,
        width,
        scale,
        label_font,
        page=page,
        total=total,
        left=f"{slide.date_text} · 数据卡片",
    )


def _draw_footer(
    draw: ImageDraw.ImageDraw,
    width: int,
    scale: float,
    font: ImageFont.FreeTypeFont,
    *,
    page: int,
    total: int,
    left: str,
) -> None:
    """Draw the counter/date block in the top-right corner.

    The bottom band is intentionally kept free: burned-in subtitles sit there.
    """
    margin = _px(88, scale)
    right = width - margin
    counter = f"{page} / {total}"
    counter_width = draw.textlength(counter, font=font)
    draw.text(
        (right - counter_width, _px(150, scale)),
        counter,
        font=font,
        fill=_TEXT_SECONDARY,
    )
    left_width = draw.textlength(left, font=font)
    draw.text(
        (right - left_width, _px(196, scale)),
        left,
        font=font,
        fill=_TEXT_MUTED,
    )


def _background(width: int, height: int) -> Image.Image:
    gradient = Image.linear_gradient("L").resize((width, height))
    canvas = ImageOps.colorize(gradient, black=_BACKGROUND_TOP, white=_BACKGROUND_BOTTOM).convert(
        "RGB"
    )
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.ellipse(
        [
            int(width * 0.42),
            -int(height * 0.18),
            int(width * 1.25),
            int(height * 0.42),
        ],
        fill=(56, 189, 248, 34),
    )
    glow_draw.ellipse(
        [
            -int(width * 0.35),
            int(height * 0.72),
            int(width * 0.55),
            int(height * 1.25),
        ],
        fill=(251, 191, 36, 18),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(width, height) * 0.05))
    combined = Image.alpha_composite(canvas.convert("RGBA"), glow)
    return combined.convert("RGB")


def _load_font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(path), size=max(8, size))
    except OSError as exc:
        raise VideoRenderError("video_card_font_missing", f"无法加载中文字体：{path}") from exc


def _draw_lines(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    lines: Sequence[str],
    font: ImageFont.FreeTypeFont,
    fill: str,
    *,
    line_height: int,
) -> int:
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height
    return y


def _draw_pills(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    tags: Iterable[str],
    font: ImageFont.FreeTypeFont,
    *,
    scale: float,
    max_width: int,
    fill: str,
    text_fill: str,
) -> int:
    pad_x = _px(20, scale)
    pad_y = _px(10, scale)
    gap = _px(12, scale)
    height = _px(52, scale)
    cursor = x
    for tag in tags:
        label = _clip(_clean(tag), 12)
        if not label:
            continue
        pill_width = int(draw.textlength(label, font=font)) + pad_x * 2
        if cursor + pill_width > x + max_width:
            break
        draw.rounded_rectangle(
            [cursor, y, cursor + pill_width, y + height],
            radius=height // 2,
            fill=fill,
        )
        draw.text((cursor + pad_x, y + pad_y), label, font=font, fill=text_fill)
        cursor += pill_width + gap
    return y + height


def _wrap(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    *,
    max_lines: int,
) -> list[str]:
    text = _clean(text)
    if not text or max_lines <= 0:
        return []
    lines: list[str] = []
    for raw in text.split("\n"):
        current = ""
        for char in raw:
            candidate = current + char
            if not current or draw.textlength(candidate, font=font) <= max_width:
                current = candidate
                continue
            lines.append(current)
            current = char
            if len(lines) >= max_lines:
                break
        if current:
            lines.append(current)
        if len(lines) >= max_lines:
            break
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    if lines and len("".join(lines)) < len(text.replace("\n", "")):
        lines[-1] = _with_ellipsis(draw, lines[-1], font, max_width)
    return lines


def _with_ellipsis(
    draw: ImageDraw.ImageDraw,
    line: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> str:
    candidate = line.rstrip("…") + "…"
    while len(candidate) > 1 and draw.textlength(candidate, font=font) > max_width:
        candidate = candidate[:-2] + "…"
    return candidate


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _clip(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _px(value: int, scale: float) -> int:
    return max(1, round(value * scale))


def _date_text(value: date) -> str:
    return f"{value.year} 年 {value.month} 月 {value.day} 日"


def _customers(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        customer_id = _clean(item.get("id"))
        name = _clean(item.get("name"))
        if not customer_id or not name:
            continue
        tags_value = item.get("tags")
        tags = (
            tuple(_clean(tag) for tag in tags_value if _clean(tag))
            if isinstance(tags_value, list)
            else ()
        )
        result.append(
            {
                "id": customer_id,
                "name": name,
                "company": _clean(item.get("company")) or None,
                "role": _clean(item.get("title")) or None,
                "tags": tags[:6],
                "visit_count": _as_int(item.get("visitCount")) or 0,
            }
        )
    return result


def _visits(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _group_visits(visits: Sequence[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for visit in visits:
        key = _clean(visit.get("customerId"))
        if key:
            grouped.setdefault(key, []).append(visit)
    return grouped


def _result_breakdown(visits: Sequence[dict[str, Any]]) -> tuple[tuple[str, int], ...]:
    counter = Counter(
        result for result in (_clean(visit.get("result")) for visit in visits) if result
    )
    if not counter:
        return ()
    top = counter.most_common(4)
    if len(counter) > len(top):
        rest = sum(counter.values()) - sum(count for _, count in top)
        top.append(("其他", rest))
    return tuple((label, count) for label, count in top)


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None
