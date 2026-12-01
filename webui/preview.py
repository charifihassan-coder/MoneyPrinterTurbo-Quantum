"""Live Pillow subtitle & platform safe-zone preview renderer for MoneyPrinterTurbo WebUI."""

from __future__ import annotations

from functools import lru_cache
import io

from PIL import Image, ImageColor, ImageDraw, ImageFont

from app.utils import file_security, utils

_ASPECT_PREVIEW_SIZES: dict[str, tuple[int, int]] = {
    "9:16": (270, 480),
    "16:9": (480, 270),
    "1:1": (360, 360),
    "4:5": (320, 400),
}


def _safe_rgba(color: str | None, default: tuple[int, int, int, int], alpha: int | None = None) -> tuple[int, int, int, int]:
    try:
        rgb = ImageColor.getrgb((color or "").strip())
        a = default[3] if alpha is None else max(0, min(255, int(alpha)))
        return (rgb[0], rgb[1], rgb[2], a)
    except ValueError:
        return default


def _load_preview_font(font_name: str | None, size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if font_name:
        try:
            font_path = file_security.resolve_path_within_directory(
                utils.font_dir(), font_name
            )
            return ImageFont.truetype(font_path, max(10, int(size_px)))
        except (ValueError, OSError):
            pass
    return ImageFont.load_default()


@lru_cache(maxsize=64)
def render_subtitle_preview_bytes(
    *,
    video_aspect: str = "9:16",
    font_name: str = "BeVietnamPro-Bold.ttf",
    font_size: int = 60,
    text_fore_color: str = "#FFFFFF",
    highlight_color: str = "#FFE600",
    stroke_color: str = "#000000",
    stroke_width: float = 2.0,
    background_color: str | bool | None = False,
    rounded_background: bool = False,
    subtitle_position: str = "tiktok_safe",
    custom_position: float = 70.0,
    display_mode: str = "karaoke",
    uppercase: bool = False,
    show_safe_zones: bool = True,
    progress_bar_enabled: bool = False,
    progress_bar_color: str = "#FF3B5C",
    hook_title_text: str = "",
    sample_text: str = "Boostez vos vidéos IA",
) -> bytes:
    """Render a lightweight PNG preview of subtitle styling and social UI safe zones."""
    width, height = _ASPECT_PREVIEW_SIZES.get(str(video_aspect), (270, 480))
    scale = width / 1080.0 if height >= width else width / 1920.0

    # Subtle dark studio gradient background so both white and colored text are clearly inspectable.
    canvas = Image.new("RGBA", (width, height), (18, 22, 34, 255))
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(20 + 22 * t)
        g = int(28 + 18 * (1 - t))
        b = int(48 + 30 * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b, 255))

    # Optional platform safe-zone overlay (TikTok / Reels / Shorts UI masks).
    pos = (subtitle_position or "bottom").strip().lower()
    if show_safe_zones and video_aspect in ("9:16", "4:5"):
        bottom_ratio = {"tiktok_safe": 0.28, "reels_safe": 0.26, "shorts_safe": 0.24}.get(pos, 0.26)
        right_ratio = {"tiktok_safe": 0.16, "reels_safe": 0.15, "shorts_safe": 0.14}.get(pos, 0.15)
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        # Top status safe margin
        top_h = int(height * 0.10)
        odraw.rectangle([0, 0, width, top_h], fill=(255, 80, 90, 42))
        # Bottom description & navigation bar area
        bot_y = int(height * (1.0 - bottom_ratio))
        odraw.rectangle([0, bot_y, width, height], fill=(255, 80, 90, 58))
        # Right social action rail (like/comment/share)
        rail_x = int(width * (1.0 - right_ratio))
        odraw.rectangle([rail_x, int(height * 0.42), width, bot_y], fill=(255, 165, 0, 55))
        # Safe-zone frame border
        odraw.rectangle(
            [int(width * 0.06), top_h, rail_x - 2, bot_y - 2],
            outline=(72, 230, 160, 190),
            width=1,
        )
        canvas = Image.alpha_composite(canvas, overlay)
        draw = ImageDraw.Draw(canvas)

    # Optional hook title banner preview.
    if (hook_title_text or "").strip():
        hook_font = _load_preview_font(font_name, max(12, int(width * 0.058)))
        h_text = hook_title_text.strip()[:40]
        h_bbox = draw.textbbox((0, 0), h_text, font=hook_font)
        hw, hh = h_bbox[2] - h_bbox[0], h_bbox[3] - h_bbox[1]
        bx = max(10, (width - hw - 24) // 2)
        by = int(height * 0.14)
        accent_rgba = _safe_rgba(progress_bar_color, (255, 59, 92, 255))
        draw.rounded_rectangle(
            [bx, by, bx + hw + 24, by + hh + 14],
            radius=8,
            fill=(12, 12, 18, 215),
            outline=accent_rgba,
            width=2,
        )
        draw.text((bx + 12, by + 6 - h_bbox[1]), h_text, font=hook_font, fill=(255, 255, 255, 255))

    # Subtitle preview text.
    preview_font_size = max(12, int(round(font_size * scale)))
    font = _load_preview_font(font_name, preview_font_size)
    text = (sample_text or "Boostez vos vidéos IA").strip()
    if uppercase:
        text = text.upper()
    words = text.split()
    if display_mode == "word_by_word" and words:
        words = [words[0]]

    fore_rgba = _safe_rgba(text_fore_color, (255, 255, 255, 255))
    hi_rgba = _safe_rgba(highlight_color, (255, 230, 0, 255))
    stroke_rgba = _safe_rgba(stroke_color, (0, 0, 0, 255))
    stroke_px = max(0, int(round(float(stroke_width) * scale * 1.4)))

    rendered_line = " ".join(words)
    bbox = draw.textbbox((0, 0), rendered_line, font=font, stroke_width=stroke_px)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]

    if pos == "top":
        y = int(height * 0.08)
    elif pos == "center":
        y = (height - text_h) // 2
    elif pos in ("two_thirds_bottom", "two_thirds", "2/3_bottom"):
        y = int((height - text_h) / 3.0)
    elif pos == "tiktok_safe":
        y = int(height * 0.66 - text_h / 2)
    elif pos == "reels_safe":
        y = int(height * 0.68 - text_h / 2)
    elif pos == "shorts_safe":
        y = int(height * 0.70 - text_h / 2)
    elif pos == "custom":
        y = int((height - text_h) * (max(0.0, min(100.0, float(custom_position))) / 100.0))
    else:
        y = int(height * 0.93 - text_h)

    x_start = max(12, (width - text_w) // 2)

    has_bg = (
        background_color is True
        or (isinstance(background_color, str) and bool(background_color.strip()))
    )
    if has_bg:
        bg_hex = background_color if isinstance(background_color, str) else "#000000"
        bg_rgba = _safe_rgba(bg_hex, (0, 0, 0, 175), alpha=155 if rounded_background else 220)
        pad_x, pad_y = 10, 6
        box = [x_start - pad_x, y - pad_y, x_start + text_w + pad_x, y + text_h + pad_y]
        if rounded_background:
            draw.rounded_rectangle(box, radius=8, fill=bg_rgba)
        else:
            draw.rectangle(box, fill=bg_rgba)

    if display_mode == "karaoke" and len(words) > 1:
        active_idx = min(1, len(words) - 1)
        cursor_x = x_start
        space_w = draw.textbbox((0, 0), " ", font=font)[2]
        for idx, word in enumerate(words):
            fill_color = hi_rgba if idx == active_idx else fore_rgba
            draw.text(
                (cursor_x, y - bbox[1]),
                word,
                font=font,
                fill=fill_color,
                stroke_width=stroke_px,
                stroke_fill=stroke_rgba,
            )
            w_box = draw.textbbox((0, 0), word, font=font, stroke_width=stroke_px)
            cursor_x += (w_box[2] - w_box[0]) + space_w
    else:
        draw.text(
            (x_start, y - bbox[1]),
            rendered_line,
            font=font,
            fill=fore_rgba,
            stroke_width=stroke_px,
            stroke_fill=stroke_rgba,
        )

    if progress_bar_enabled:
        bar_h = max(4, int(height * 0.012))
        bar_rgba = _safe_rgba(progress_bar_color, (255, 59, 92, 240))
        draw.rectangle([0, height - bar_h, int(width * 0.62), height], fill=bar_rgba)

    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()
