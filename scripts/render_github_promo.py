"""Render a studio-grade 1080p GitHub launch promo video for MoneyPrinterTurbo Pro.

Outputs (under ``docs/media/``):
- ``promo-github-1080p.mp4``  : 1920x1080 30fps H.264 (+faststart, BT.709, -14 LUFS mastered BGM, < 10 MB for GitHub README)
- ``promo-preview.gif``       : 800x450 optimized animated GIF teaser (two-pass palettegen/paletteuse)
- ``promo-poster.png``        : 1920x1080 hero cover / social preview poster

Usage:
    uv run --no-sync python scripts/render_github_promo.py
"""

from __future__ import annotations

import argparse
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.utils import utils  # noqa: E402

WIDTH, HEIGHT = 1920, 1080
FPS = 30
DURATION = 30.0
TOTAL_FRAMES = int(DURATION * FPS)
TRANSITION_SEC = 0.45

# Scene boundaries (start, end)
SCENES: list[tuple[str, float, float]] = [
    ("hero", 0.0, 4.8),
    ("video_engine", 4.8, 10.2),
    ("pipeline_cli", 10.2, 15.6),
    ("post_quantum", 15.6, 21.2),
    ("webui_accounts", 21.2, 26.0),
    ("outro", 26.0, 30.0),
]

# Design tokens — Obsidian Studio × Electric Cyan × Post-Quantum Emerald
BG_BASE = (7, 10, 20)
SURFACE = (15, 22, 39)
SURFACE_ELEV = (22, 32, 56)
BORDER_SUBTLE = (46, 62, 98)
TEXT_PRIMARY = (244, 247, 255)
TEXT_SECONDARY = (156, 173, 206)
TEXT_MUTED = (104, 122, 158)
CYAN = (34, 211, 238)
EMERALD = (16, 185, 129)
VIOLET = (139, 92, 246)
AMBER = (251, 191, 36)
ROSE = (244, 63, 94)

FONT_BOLD = str(ROOT_DIR / "resource" / "fonts" / "BeVietnamPro-Bold.ttf")
FONT_MED = str(ROOT_DIR / "resource" / "fonts" / "BeVietnamPro-Medium.ttf")
FONT_MONO = (
    "/System/Library/Fonts/SFNSMono.ttf"
    if os.path.isfile("/System/Library/Fonts/SFNSMono.ttf")
    else "/System/Library/Fonts/Menlo.ttc"
    if os.path.isfile("/System/Library/Fonts/Menlo.ttc")
    else FONT_MED
)
BGM_PATH = str(ROOT_DIR / "resource" / "songs" / "output019.mp3")

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}
LANG = "fr"


def _l(fr: str, en: str) -> str:
    return en if LANG == "en" else fr


def get_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    key = (path, size)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(path, size)
    return _FONT_CACHE[key]


def clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def ease_out_cubic(x: float) -> float:
    t = clamp01(x)
    return 1.0 - (1.0 - t) ** 3


def ease_out_back(x: float) -> float:
    t = clamp01(x)
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)


def lerp_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    u = clamp01(t)
    return (
        int(c1[0] + (c2[0] - c1[0]) * u),
        int(c1[1] + (c2[1] - c1[1]) * u),
        int(c1[2] + (c2[2] - c1[2]) * u),
    )


def build_base_backdrop() -> np.ndarray:
    """Pre-compute dark studio gradient + subtle architectural grid once for fast rendering."""
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH].astype(np.float32)
    nx = xx / WIDTH
    ny = yy / HEIGHT

    # Deep midnight gradient
    r = np.full((HEIGHT, WIDTH), BG_BASE[0], dtype=np.float32) + ny * 6.0
    g = np.full((HEIGHT, WIDTH), BG_BASE[1], dtype=np.float32) + ny * 10.0
    b = np.full((HEIGHT, WIDTH), BG_BASE[2], dtype=np.float32) + ny * 22.0

    # Top-left electric cyan ambient glow
    d1 = np.sqrt(((nx - 0.16) * 1.45) ** 2 + ((ny - 0.18) * 1.1) ** 2)
    glow1 = np.clip(1.0 - d1 / 0.72, 0.0, 1.0) ** 2.4
    r += glow1 * 18.0
    g += glow1 * 62.0
    b += glow1 * 95.0

    # Bottom-right post-quantum emerald/violet glow
    d2 = np.sqrt(((nx - 0.84) * 1.35) ** 2 + ((ny - 0.80) * 1.1) ** 2)
    glow2 = np.clip(1.0 - d2 / 0.78, 0.0, 1.0) ** 2.6
    r += glow2 * 14.0
    g += glow2 * 56.0
    b += glow2 * 64.0

    # Subtle dot matrix grid every 48px
    dot_mask = ((yy.astype(np.int32) % 48) == 0) & ((xx.astype(np.int32) % 48) == 0)
    r[dot_mask] += 18.0
    g[dot_mask] += 26.0
    b[dot_mask] += 44.0

    rgb = np.stack([np.clip(r, 0, 255), np.clip(g, 0, 255), np.clip(b, 0, 255)], axis=2)
    return rgb.astype(np.uint8)


def draw_centered_text(
    draw: ImageDraw.ImageDraw,
    y: float,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, ...],
    cx: float = WIDTH / 2.0,
) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((cx - tw / 2.0, y - bbox[1]), text, font=font, fill=fill)
    return tw, th


def draw_pill(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    font: ImageFont.FreeTypeFont,
    accent: tuple[int, int, int],
    *,
    centered: bool = False,
    pad_x: int = 24,
    pad_y: int = 11,
    alpha: float = 1.0,
) -> tuple[float, float]:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    w = tw + pad_x * 2
    h = th + pad_y * 2
    left = x - w / 2.0 if centered else x
    a = clamp01(alpha)
    bg_fill = (accent[0], accent[1], accent[2], int(34 * a))
    border = (accent[0], accent[1], accent[2], int(185 * a))
    text_col = (
        min(255, accent[0] + 75),
        min(255, accent[1] + 75),
        min(255, accent[2] + 75),
        int(255 * a),
    )
    draw.rounded_rectangle(
        [left, y, left + w, y + h],
        radius=int(h / 2),
        fill=bg_fill,
        outline=border,
        width=2,
    )
    draw.text((left + pad_x, y + pad_y - bbox[1]), text, font=font, fill=text_col)
    return w, h


def draw_card(
    draw: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    *,
    accent: tuple[int, int, int] = CYAN,
    alpha: float = 1.0,
    radius: int = 22,
    border_width: int = 2,
    fill_rgb: tuple[int, int, int] = SURFACE,
) -> None:
    a = clamp01(alpha)
    x0, y0, x1, y1 = box
    draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius,
        fill=(fill_rgb[0], fill_rgb[1], fill_rgb[2], int(232 * a)),
        outline=(accent[0], accent[1], accent[2], int(125 * a)),
        width=border_width,
    )
    # Subtle top accent bar
    draw.rounded_rectangle(
        [x0 + 24, y0, x0 + 110, y0 + 4],
        radius=2,
        fill=(accent[0], accent[1], accent[2], int(235 * a)),
    )


def draw_global_chrome(
    draw: ImageDraw.ImageDraw,
    global_t: float,
    scene_idx: int,
) -> None:
    """Persistent subtle top brand bar + bottom glowing progress bar."""
    # Top-left minimal brand mark
    dot_col = EMERALD if scene_idx == 3 else CYAN
    draw.ellipse([72, 46, 86, 60], fill=(*dot_col, 240))
    draw.text(
        (100, 38),
        _l("MoneyPrinterTurbo PRO", "MoneyPrinterTurbo Quantum"),
        font=get_font(FONT_BOLD, 22),
        fill=(*TEXT_PRIMARY, 220),
    )
    draw.text(
        (430 if LANG == "en" else 382, 40),
        "v2.0 · Post-Quantum Edition",
        font=get_font(FONT_MED, 19),
        fill=(*TEXT_MUTED, 210),
    )

    # Top-right scene indicator dots
    for i in range(len(SCENES)):
        cx = WIDTH - 72 - (len(SCENES) - 1 - i) * 26
        is_curr = i == scene_idx
        rad = 6 if is_curr else 4
        col = (*dot_col, 240) if is_curr else (*BORDER_SUBTLE, 160)
        draw.ellipse([cx - rad, 53 - rad, cx + rad, 53 + rad], fill=col)

    # Bottom glowing progress bar
    progress = clamp01(global_t / DURATION)
    bar_h = 6
    draw.rectangle([0, HEIGHT - bar_h, WIDTH, HEIGHT], fill=(22, 32, 56, 200))
    fill_w = int(WIDTH * progress)
    if fill_w > 0:
        bar_col = lerp_color(CYAN, EMERALD, progress)
        draw.rectangle([0, HEIGHT - bar_h, fill_w, HEIGHT], fill=(*bar_col, 255))


# ---------------------------------------------------------------------------
# Scene Renderers (each draws onto an RGBA overlay for crisp alpha blending)
# ---------------------------------------------------------------------------


def render_scene_hero(draw: ImageDraw.ImageDraw, lt: float, dur: float) -> None:
    p_badge = ease_out_cubic(lt / 0.55)
    p_title = ease_out_cubic((lt - 0.20) / 0.65)
    p_sub = ease_out_cubic((lt - 0.55) / 0.65)
    p_pills = ease_out_cubic((lt - 0.95) / 0.70)

    # Subtle decorative orbital rings in background
    cx, cy = WIDTH // 2, HEIGHT // 2 - 20
    pulse = math.sin(lt * 2.2) * 14
    for idx, base_r in enumerate((290, 420, 560)):
        r = base_r + pulse * (0.4 + idx * 0.25)
        alpha = int((34 - idx * 9) * p_title)
        draw.ellipse(
            [cx - r, cy - r, cx + r, cy + r],
            outline=(*CYAN, max(0, alpha)),
            width=2,
        )

    # Top badge
    draw_pill(
        draw,
        WIDTH / 2.0,
        240 + (1.0 - p_badge) * 26,
        _l(
            "OPEN SOURCE  ·  APPLE SILICON GPU  ·  POST-QUANTIQUE",
            "OPEN SOURCE  ·  APPLE SILICON GPU  ·  POST-QUANTUM NATIVE",
        ),
        get_font(FONT_BOLD, 21),
        EMERALD,
        centered=True,
        alpha=p_badge,
    )

    # Main brand headline
    title_y = 338 + (1.0 - p_title) * 44
    draw_centered_text(
        draw,
        title_y,
        "MoneyPrinterTurbo",
        get_font(FONT_BOLD, 120),
        (*TEXT_PRIMARY, int(255 * p_title)),
    )
    # "QUANTUM / PRO" accent lockup
    draw_centered_text(
        draw,
        title_y + 136,
        _l("EDITION PRO · POST-QUANTIQUE", "QUANTUM EDITION · FIPS 203 & 204"),
        get_font(FONT_BOLD, 46),
        (*CYAN, int(255 * p_title)),
    )

    # Value proposition
    sub_y = 576 + (1.0 - p_sub) * 28
    draw_centered_text(
        draw,
        sub_y,
        _l(
            "Générez des vidéos courtes virales en 1 clic.",
            "Turn any prompt into studio-grade viral short videos in 1 click.",
        ),
        get_font(FONT_MED, 36),
        (*TEXT_SECONDARY, int(245 * p_sub)),
    )
    draw_centered_text(
        draw,
        sub_y + 52,
        _l(
            "Moteur FFmpeg natif · Studio 100 % Français · Chiffrement FIPS 203 & 204.",
            "Native FFmpeg Karaoke · Apple Silicon GPU · Hybrid ML-KEM-768 + ML-DSA-65.",
        ),
        get_font(FONT_MED, 30),
        (*TEXT_MUTED, int(235 * p_sub)),
    )

    # Bottom feature pills staggered
    pills = [
        ("Karaoke ASS", CYAN),
        ("Audio -14 LUFS", VIOLET),
        ("ML-KEM-768 + ML-DSA-65", EMERALD),
        (_l("CLI Batch & Webhooks", "Parallel CLI & Webhooks"), AMBER),
    ]
    pill_font = get_font(FONT_BOLD, 23)
    widths = [draw.textbbox((0, 0), lbl, font=pill_font)[2] + 48 for lbl, _ in pills]
    gap = 22
    total_w = sum(widths) + gap * (len(pills) - 1)
    cur_x = (WIDTH - total_w) / 2.0
    for idx, ((lbl, col), pw) in enumerate(zip(pills, widths)):
        stagger = ease_out_back((lt - 0.95 - idx * 0.14) / 0.55)
        draw_pill(
            draw,
            cur_x,
            746 + (1.0 - stagger) * 32,
            lbl,
            pill_font,
            col,
            alpha=min(1.0, p_pills * clamp01((lt - 0.90 - idx * 0.14) / 0.35)),
        )
        cur_x += pw + gap


def render_scene_video_engine(draw: ImageDraw.ImageDraw, lt: float, dur: float) -> None:
    p_head = ease_out_cubic(lt / 0.55)

    draw_pill(
        draw,
        104,
        130,
        _l("01 · MOTEUR VIDÉO, AUDIO & SOUS-TITRES", "01 · NATIVE FFMPEG VIDEO, AUDIO & CAPTIONS"),
        get_font(FONT_BOLD, 20),
        CYAN,
        alpha=p_head,
    )
    draw.text(
        (104, 194 + (1.0 - p_head) * 28),
        _l("Montage digne d'un studio,", "Studio-grade editing,"),
        font=get_font(FONT_BOLD, 62),
        fill=(*TEXT_PRIMARY, int(255 * p_head)),
    )
    draw.text(
        (104, 268 + (1.0 - p_head) * 28),
        _l("100 % automatisé par FFmpeg.", "100% automated in FFmpeg."),
        font=get_font(FONT_BOLD, 62),
        fill=(*CYAN, int(255 * p_head)),
    )

    cards = [
        (
            _l("Sous-titres Karaoke ASS", "Active-Word ASS Karaoke"),
            _l(
                "Mot actif surligné, pop-spring & zones sûres TikTok / Reels / Shorts.",
                "Highlighted active word, pop-spring & TikTok / Reels / Shorts safe zones.",
            ),
            AMBER,
        ),
        (
            _l("Audio Mastering Broadcast", "Broadcast Audio Mastering"),
            _l(
                "Auto-ducking BGM sous la voix (sidechaincompress) + normalisation -14 LUFS.",
                "Automatic voiceover BGM ducking (sidechaincompress) + -14 LUFS loudness.",
            ),
            VIOLET,
        ),
        (
            _l("Transitions xfade & Ken Burns", "xfade Transitions & Ken Burns"),
            _l(
                "CrossDissolve, SmoothLeft, FlashWhite, Blur Pad & formats 9:16, 16:9, 1:1, 4:5.",
                "CrossDissolve, SmoothLeft, FlashWhite, Blur Pad & 9:16, 16:9, 1:1, 4:5 ratios.",
            ),
            CYAN,
        ),
        (
            _l("Accélération Apple Silicon GPU", "Apple Silicon GPU Acceleration"),
            _l(
                "Encodage matériel h264_videotoolbox / hevc_videotoolbox (+faststart, BT.709).",
                "Hardware h264_videotoolbox / hevc_videotoolbox (+faststart, BT.709 color).",
            ),
            EMERALD,
        ),
    ]
    for i, (title, desc, col) in enumerate(cards):
        stagger = ease_out_cubic((lt - 0.35 - i * 0.20) / 0.55)
        y0 = 382 + i * 146 + (1.0 - stagger) * 32
        draw_card(draw, (104, y0, 1140, y0 + 124), accent=col, alpha=stagger)
        draw.text(
            (136, y0 + 22),
            title,
            font=get_font(FONT_BOLD, 30),
            fill=(*TEXT_PRIMARY, int(255 * stagger)),
        )
        draw.text(
            (136, y0 + 66),
            desc,
            font=get_font(FONT_MED, 22),
            fill=(*TEXT_SECONDARY, int(235 * stagger)),
        )

    # Right side: Realistic animated 9:16 creator phone frame showing live Karaoke + Safe Zones!
    p_phone = ease_out_cubic((lt - 0.30) / 0.70)
    px0, py0 = 1310, 134 + (1.0 - p_phone) * 44
    pw, ph = 468, 832
    # Phone chassis
    draw.rounded_rectangle(
        [px0 - 14, py0 - 14, px0 + pw + 14, py0 + ph + 14],
        radius=52,
        fill=(14, 18, 30, int(250 * p_phone)),
        outline=(*CYAN, int(170 * p_phone)),
        width=3,
    )
    # Screen gradient backdrop
    draw.rounded_rectangle(
        [px0, py0, px0 + pw, py0 + ph],
        radius=40,
        fill=(18, 28, 52, int(245 * p_phone)),
    )
    # Dynamic Island notch
    draw.rounded_rectangle(
        [px0 + pw / 2 - 58, py0 + 14, px0 + pw / 2 + 58, py0 + 36],
        radius=11,
        fill=(6, 8, 14, int(255 * p_phone)),
    )

    # TikTok Safe-Zone guide overlays
    safe_alpha = int(52 * p_phone)
    bot_y = py0 + int(ph * 0.73)
    rail_x = px0 + int(pw * 0.84)
    draw.rectangle([px0 + 6, bot_y, px0 + pw - 6, py0 + ph - 26], fill=(*ROSE, safe_alpha))
    draw.rectangle([rail_x, py0 + int(ph * 0.42), px0 + pw - 6, bot_y], fill=(*AMBER, safe_alpha))
    draw.rounded_rectangle(
        [px0 + 22, py0 + 78, rail_x - 8, bot_y - 8],
        radius=16,
        outline=(*EMERALD, int(185 * p_phone)),
        width=2,
    )
    draw.text(
        (px0 + 34, py0 + 88),
        _l("ZONE SÛRE TIKTOK / REELS", "TIKTOK / REELS SAFE ZONE"),
        font=get_font(FONT_BOLD, 16),
        fill=(*EMERALD, int(225 * p_phone)),
    )

    # Opening Hook Banner inside phone
    draw.rounded_rectangle(
        [px0 + 48, py0 + 146, px0 + pw - 48, py0 + 206],
        radius=14,
        fill=(10, 12, 22, int(230 * p_phone)),
        outline=(*ROSE, int(235 * p_phone)),
        width=2,
    )
    draw_centered_text(
        draw,
        py0 + 162,
        _l("3 SECRETS VIDÉO IA", "3 AI VIDEO SECRETS"),
        get_font(FONT_BOLD, 24),
        (*TEXT_PRIMARY, int(255 * p_phone)),
        cx=px0 + pw / 2.0,
    )

    # Animated waveform visualizer representing -14 LUFS voiceover + ducked BGM
    wave_cy = py0 + 360
    for b_idx in range(22):
        bx = px0 + 52 + b_idx * 17
        amp = 24 + int(56 * abs(math.sin(lt * 5.8 + b_idx * 0.55)))
        bcol = CYAN if b_idx % 2 == 0 else VIOLET
        draw.rounded_rectangle(
            [bx, wave_cy - amp, bx + 9, wave_cy + amp],
            radius=4,
            fill=(*bcol, int(210 * p_phone)),
        )
    draw_centered_text(
        draw,
        wave_cy + 94,
        _l("DUCKING + -14 LUFS ACTIF", "DUCKING + -14 LUFS ACTIVE"),
        get_font(FONT_BOLD, 17),
        (*TEXT_SECONDARY, int(220 * p_phone)),
        cx=px0 + pw / 2.0,
    )

    # Animated Karaoke Word-by-Word Highlight centered cleanly inside the TikTok Safe Zone!
    safe_cx = (px0 + 22 + rail_x - 8) / 2.0
    k_lines = (
        [["BOOST", "YOUR"], ["AI", "VIDEOS"]]
        if LANG == "en"
        else [["BOOSTEZ", "VOS"], ["VIDÉOS", "IA"]]
    )
    flat_words = [w for row in k_lines for w in row]
    active_word = int((lt * 1.9)) % len(flat_words)
    k_font = get_font(FONT_BOLD, 32)
    word_idx = 0
    for row_i, row_words in enumerate(k_lines):
        line_y = py0 + 498 + row_i * 54
        total_lw = (
            sum(draw.textbbox((0, 0), w, font=k_font)[2] for w in row_words)
            + 16 * (len(row_words) - 1)
        )
        wx = safe_cx - total_lw / 2.0
        for w in row_words:
            wb = draw.textbbox((0, 0), w, font=k_font)
            ww, wh = wb[2] - wb[0], wb[3] - wb[1]
            is_act = word_idx == active_word
            if is_act:
                draw.rounded_rectangle(
                    [wx - 9, line_y - 7, wx + ww + 9, line_y + wh + 9],
                    radius=10,
                    fill=(*AMBER, int(240 * p_phone)),
                )
                txt_col = (12, 14, 22, int(255 * p_phone))
            else:
                txt_col = (*TEXT_PRIMARY, int(245 * p_phone))
            draw.text((wx, line_y - wb[1]), w, font=k_font, fill=txt_col)
            wx += ww + 16
            word_idx += 1

    # Retention progress bar inside phone
    p_bar_w = int((pw - 32) * clamp01(lt / dur))
    draw.rounded_rectangle(
        [px0 + 16, py0 + ph - 22, px0 + 16 + max(20, p_bar_w), py0 + ph - 12],
        radius=5,
        fill=(*ROSE, int(245 * p_phone)),
    )


def render_scene_pipeline_cli(draw: ImageDraw.ImageDraw, lt: float, dur: float) -> None:
    p_head = ease_out_cubic(lt / 0.55)
    draw_pill(
        draw,
        104,
        130,
        _l("02 · PIPELINE IA, CHECKPOINTS & CLI BATCH", "02 · AI PIPELINE, CHECKPOINTS & BATCH CLI"),
        get_font(FONT_BOLD, 20),
        VIOLET,
        alpha=p_head,
    )
    draw.text(
        (104, 194 + (1.0 - p_head) * 28),
        _l("De l'idée à 100 vidéos,", "From 1 prompt to 100 videos,"),
        font=get_font(FONT_BOLD, 56 if LANG == "en" else 60),
        fill=(*TEXT_PRIMARY, int(255 * p_head)),
    )
    draw.text(
        (104, 266 + (1.0 - p_head) * 28),
        _l("zéro étape gaspillée.", "zero wasted compute."),
        font=get_font(FONT_BOLD, 56 if LANG == "en" else 60),
        fill=(*VIOLET, int(255 * p_head)),
    )

    items = [
        (
            _l("5 Structures Narratives IA", "5 AI Narrative Presets"),
            _l(
                "viral_hook, explainer, storytelling, listicle & news_flash\navec conservation des balises [pause].",
                "viral_hook, explainer, storytelling, listicle & news_flash\nwith preserved [pause: ...] timing tags.",
            ),
            CYAN,
        ),
        (
            _l("Checkpoints & Reprise Atomique", "Atomic Stage Checkpoints"),
            _l(
                "Reprise directe à l'étape exacte après erreur\n(--resume / POST /api/v1/tasks/{id}/retry).",
                "Resume directly from the last verified stage\n(--resume / POST /api/v1/tasks/{id}/retry).",
            ),
            EMERALD,
        ),
        (
            _l("Batch Parallèle CSV / YAML / JSON", "Parallel CSV / YAML / JSON Batch"),
            _l(
                "Workers multi-threads, fallback LLM/stock,\nminiature cover-1.jpg & pack SEO metadata.json.",
                "Multi-worker queues, LLM/stock fallback chains,\ncover-1.jpg thumbnails & SEO metadata.json.",
            ),
            AMBER,
        ),
    ]
    for i, (t_str, d_str, col) in enumerate(items):
        st = ease_out_cubic((lt - 0.35 - i * 0.22) / 0.55)
        y0 = 382 + i * 172 + (1.0 - st) * 30
        draw_card(draw, (104, y0, 880, y0 + 150), accent=col, alpha=st)
        draw.text((136, y0 + 22), t_str, font=get_font(FONT_BOLD, 28), fill=(*TEXT_PRIMARY, int(255 * st)))
        for li, line in enumerate(d_str.splitlines()):
            draw.text(
                (136, y0 + 68 + li * 32),
                line,
                font=get_font(FONT_MED, 21),
                fill=(*TEXT_SECONDARY, int(235 * st)),
            )

    # Right: Animated macOS Terminal demonstrating parallel CSV batch + webhooks
    p_term = ease_out_cubic((lt - 0.25) / 0.65)
    tx0, ty0, tx1, ty1 = 936, 178 + (1.0 - p_term) * 36, 1816, 892 + (1.0 - p_term) * 36
    draw.rounded_rectangle(
        [tx0, ty0, tx1, ty1],
        radius=24,
        fill=(10, 14, 24, int(248 * p_term)),
        outline=(*VIOLET, int(155 * p_term)),
        width=2,
    )
    # macOS traffic lights header
    draw.rounded_rectangle([tx0, ty0, tx1, ty0 + 52], radius=24, fill=(18, 25, 42, int(248 * p_term)))
    draw.rectangle([tx0, ty0 + 28, tx1, ty0 + 52], fill=(18, 25, 42, int(248 * p_term)))
    for idx, c in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
        draw.ellipse([tx0 + 24 + idx * 26, ty0 + 18, tx0 + 40 + idx * 26, ty0 + 34], fill=(*c, int(240 * p_term)))
    draw.text(
        (tx0 + 124, ty0 + 14),
        "zsh — MoneyPrinterTurbo Pro CLI",
        font=get_font(FONT_MONO, 19),
        fill=(*TEXT_MUTED, int(230 * p_term)),
    )

    # Animated terminal lines appearing progressively
    term_lines = [
        (0.45, "$ uv run python cli.py \\", CYAN),
        (0.70, "    --batch-file campagnes.csv --workers 4 \\", TEXT_PRIMARY),
        (0.95, "    --script-preset viral_hook --audio-ducking \\", TEXT_PRIMARY),
        (1.20, "    --audio-loudnorm --generate-thumbnail \\", TEXT_PRIMARY),
        (1.45, "    --export-seo-metadata --resume-batch run.jsonl", TEXT_PRIMARY),
        (2.05, "", TEXT_MUTED),
        (2.15, "[checkpoint] script ✓  terms ✓  audio ✓  ass ✓", EMERALD),
        (2.60, "[ffmpeg]     h264_videotoolbox + xfade + -14 LUFS", CYAN),
        (3.05, "[artifacts]  final-1.mp4 · cover-1.jpg · metadata.json", AMBER),
        (3.50, "[webhook]    HMAC-SHA512 + ML-DSA-65 · HTTP 200 OK", EMERALD),
        (3.95, "", TEXT_MUTED),
        (4.05, '{"total": 12, "succeeded": 12, "failed": 0}', EMERALD),
    ]
    mono = get_font(FONT_MONO, 21)
    ly = ty0 + 84
    for reveal_at, line, col in term_lines:
        if lt < reveal_at:
            continue
        # Typing animation for command lines, instant fade for output
        if reveal_at <= 1.50:
            frac = clamp01((lt - reveal_at) / 0.35)
            shown = line[: max(1, int(len(line) * frac))]
        else:
            shown = line
        alpha_l = clamp01((lt - reveal_at) / 0.25)
        draw.text((tx0 + 30, ly), shown, font=mono, fill=(*col, int(250 * alpha_l * p_term)))
        ly += 44

    # Blinking cursor at bottom
    if int(lt * 3) % 2 == 0 and lt > 4.2:
        draw.rectangle([tx0 + 30, ly + 4, tx0 + 44, ly + 28], fill=(*EMERALD, 230))


def render_scene_post_quantum(draw: ImageDraw.ImageDraw, lt: float, dur: float) -> None:
    p_head = ease_out_cubic(lt / 0.55)
    # Center dramatic hero header for the flagship PQC differentiator
    draw_pill(
        draw,
        WIDTH / 2.0,
        118,
        _l(
            "03 · SÉCURITÉ POST-QUANTIQUE NATIVE  ·  PREMIÈRE SUR CE CRÉNEAU",
            "03 · NATIVE POST-QUANTUM SECURITY  ·  FIRST IN AI VIDEO",
        ),
        get_font(FONT_BOLD, 21),
        EMERALD,
        centered=True,
        alpha=p_head,
    )
    draw_centered_text(
        draw,
        186 + (1.0 - p_head) * 30,
        _l("Prêt pour l'ère Post-Quantique.", "Built for the Post-Quantum Era."),
        get_font(FONT_BOLD, 74),
        (*TEXT_PRIMARY, int(255 * p_head)),
    )
    draw_centered_text(
        draw,
        276 + (1.0 - p_head) * 24,
        _l(
            "Standards NIST FIPS 203 & FIPS 204 natifs via OpenSSL 3.5.8 & cryptography 50.",
            "Native NIST FIPS 203 & FIPS 204 primitives via OpenSSL 3.5.8 & cryptography 50.",
        ),
        get_font(FONT_MED, 28),
        (*EMERALD, int(240 * p_head)),
    )

    # 2x2 PQC architecture bento grid
    grid = [
        (
            "FIPS 203 · ML-KEM-768",
            _l("Coffre Hybride Chiffré", "Hybrid Encrypted PQC Vault"),
            _l(
                "X25519 + ML-KEM-768 + HKDF-SHA512 + AES-256-GCM.\nChiffre secrets, config et exports d'identifiants au repos.",
                "X25519 + ML-KEM-768 + HKDF-SHA512 + AES-256-GCM.\nEncrypts secrets, config & credential exports at rest.",
            ),
            EMERALD,
        ),
        (
            "FIPS 204 · ML-DSA-65",
            _l("Signatures Post-Quantiques", "Post-Quantum Signatures"),
            _l(
                "Webhooks signés en double (HMAC-SHA512 + ML-DSA-65)\net signature/vérification CLI de tous vos artefacts.",
                "Dual-signed webhooks (HMAC-SHA512 + ML-DSA-65)\nplus CLI signing & verification for every artifact.",
            ),
            CYAN,
        ),
        (
            "CNSA 2.0 · 512-BIT",
            _l("Clés 384-bit & SHA3-512", "384-bit Keys & SHA3-512"),
            _l(
                "Clés API dédiées par compte stockées en SHA3-512,\nmots de passe scrypt 512-bit & TLS 1.3 X25519MLKEM768.",
                "Per-account API keys hashed with SHA3-512,\n512-bit scrypt passwords & TLS 1.3 X25519MLKEM768.",
            ),
            VIOLET,
        ),
        (
            _l("ZERO TRUST · DURCI", "ZERO TRUST · HARDENED"),
            _l("Défense en Profondeur", "Defense in Depth"),
            _l(
                "Garde SSRF globale, Rate-Limiting par route, SQLite WAL,\nDocker non-root & endpoints /healthz + /pqc/public-keys.",
                "Global SSRF guard, per-route rate limiting, SQLite WAL,\nnon-root Docker & live /healthz + /pqc/public-keys.",
            ),
            AMBER,
        ),
    ]
    cw, ch = 840, 218
    gap_x, gap_y = 40, 32
    start_x = (WIDTH - (cw * 2 + gap_x)) / 2.0
    start_y = 356

    for idx, (tag, title, body, col) in enumerate(grid):
        r_idx, c_idx = divmod(idx, 2)
        st = ease_out_cubic((lt - 0.30 - idx * 0.18) / 0.55)
        x0 = start_x + c_idx * (cw + gap_x)
        y0 = start_y + r_idx * (ch + gap_y) + (1.0 - st) * 32
        draw_card(draw, (x0, y0, x0 + cw, y0 + ch), accent=col, alpha=st)
        draw_pill(draw, x0 + 28, y0 + 22, tag, get_font(FONT_BOLD, 18), col, pad_x=16, pad_y=6, alpha=st)
        draw.text((x0 + 28, y0 + 72), title, font=get_font(FONT_BOLD, 30), fill=(*TEXT_PRIMARY, int(255 * st)))
        for li, line in enumerate(body.splitlines()):
            draw.text(
                (x0 + 28, y0 + 118 + li * 34),
                line,
                font=get_font(FONT_MED, 21),
                fill=(*TEXT_SECONDARY, int(235 * st)),
            )

    # Bottom live /healthz verification strip
    p_bar = ease_out_cubic((lt - 1.25) / 0.55)
    by = 856 + (1.0 - p_bar) * 20
    draw.rounded_rectangle(
        [start_x, by, start_x + cw * 2 + gap_x, by + 76],
        radius=18,
        fill=(10, 26, 28, int(240 * p_bar)),
        outline=(*EMERALD, int(190 * p_bar)),
        width=2,
    )
    draw.text(
        (start_x + 32, by + 23),
        'GET /healthz  →  "pqc": { "ready": true, "standards": ["FIPS-203", "FIPS-204"], "tls_hybrid_mlkem_ready": true }',
        font=get_font(FONT_MONO, 22),
        fill=(*EMERALD, int(255 * p_bar)),
    )


def render_scene_webui_accounts(draw: ImageDraw.ImageDraw, lt: float, dur: float) -> None:
    p_head = ease_out_cubic(lt / 0.55)
    draw_pill(
        draw,
        104,
        124,
        _l(
            "04 · WEBUI PRO STUDIO, FRANÇAIS 100 % & MULTI-COMPTES",
            "04 · PRO STUDIO WEBUI, I18N & AUTO MULTI-ACCOUNTS",
        ),
        get_font(FONT_BOLD, 20),
        AMBER,
        alpha=p_head,
    )
    draw.text(
        (104, 186 + (1.0 - p_head) * 26),
        _l("Interface Pro Studio &", "Pro Studio WebUI &"),
        font=get_font(FONT_BOLD, 62),
        fill=(*TEXT_PRIMARY, int(255 * p_head)),
    )
    draw.text(
        (104, 258 + (1.0 - p_head) * 26),
        _l("comptes auto en 1 clic.", "1-click auto-provisioned accounts."),
        font=get_font(FONT_BOLD, 62),
        fill=(*AMBER, int(255 * p_head)),
    )

    # Animated KPI stat row
    kpis = [
        (3950, "+", _l("Tests vérifiés", "Passing Tests"), EMERALD),
        (839, "/839", _l("Clés FR (100 %)", "EN/FR/ZH Parity"), CYAN),
        (4, " presets", _l("Modèles 1-clic", "1-Click Templates"), VIOLET),
        (0, "", _l("Erreur Ruff", "Ruff Lint Errors"), AMBER),
    ]
    kw = 408
    gap = 28
    kx0 = 104
    ky0 = 374
    for idx, (target_num, suffix, label, col) in enumerate(kpis):
        st = ease_out_cubic((lt - 0.25 - idx * 0.14) / 0.65)
        cnt = int(round(target_num * ease_out_cubic((lt - 0.20) / 1.45)))
        val_txt = f"{cnt:,}".replace(",", " ") + suffix
        x0 = kx0 + idx * (kw + gap)
        y0 = ky0 + (1.0 - st) * 28
        draw_card(draw, (x0, y0, x0 + kw, y0 + 186), accent=col, alpha=st)
        draw.text((x0 + 30, y0 + 32), val_txt, font=get_font(FONT_BOLD, 56), fill=(*col, int(255 * st)))
        draw.text((x0 + 30, y0 + 114), label, font=get_font(FONT_MED, 25), fill=(*TEXT_SECONDARY, int(240 * st)))

    # Bottom two wide feature showcases
    p_bot = ease_out_cubic((lt - 0.65) / 0.60)
    by0 = 602 + (1.0 - p_bot) * 32
    draw_card(draw, (104, by0, 944, by0 + 318), accent=CYAN, alpha=p_bot)
    draw.text(
        (138, by0 + 28),
        _l("WebUI Pro Studio & Desktop Tauri", "Pro Studio WebUI & Tauri Desktop"),
        font=get_font(FONT_BOLD, 32),
        fill=(*TEXT_PRIMARY, int(255 * p_bot)),
    )
    bullets_left = (
        [
            "• 4 ready-to-ship presets (TikTok, Shorts, YouTube 16:9, IG 4:5)",
            "• Live Pillow caption + social safe-zone visual preview",
            "• Curated 29-track BGM catalog + script-language voice filter",
            "• Searchable task history (50 jobs) & EN/FR/ZH Tauri Desktop",
        ]
        if LANG == "en"
        else [
            "• 4 modèles prêts à l'emploi (TikTok, Shorts, YouTube 16:9, Insta 4:5)",
            "• Aperçu Pillow temps réel des sous-titres + zones sûres sociales",
            "• Catalogue de 29 BGM nommées en FR/EN + filtre des voix par langue",
            "• Recherche dans l'historique (50 tâches) & Desktop Tauri FR/EN/ZH",
        ]
    )
    for i, b in enumerate(bullets_left):
        draw.text((138, by0 + 92 + i * 50), b, font=get_font(FONT_MED, 22), fill=(*TEXT_SECONDARY, int(240 * p_bot)))

    draw_card(draw, (976, by0, 1816, by0 + 318), accent=EMERALD, alpha=p_bot)
    draw.text(
        (1010, by0 + 28),
        _l("Multi-Comptes & Provisionnement Auto", "Multi-User Auto-Provisioning"),
        font=get_font(FONT_BOLD, 32),
        fill=(*TEXT_PRIMARY, int(255 * p_bot)),
    )
    bullets_right = (
        [
            "• 1-click batch account creation (WebUI, /accounts/auto & CLI)",
            "• High-entropy scrypt passwords + dedicated mpt_… SHA3-512 keys",
            "• Export as JSON / CSV or ML-KEM-768 encrypted PQC Vault",
            "• Role-based access control (admin / creator / viewer) + login gate",
        ]
        if LANG == "en"
        else [
            "• Création auto en lot (WebUI, API /accounts/auto & CLI)",
            "• Mots de passe haute entropie scrypt + clés API mpt_… (SHA3-512)",
            "• Export immédiat JSON / CSV ou Coffre chiffré ML-KEM-768",
            "• Contrôle par rôles (admin / creator / viewer) + login WebUI",
        ]
    )
    for i, b in enumerate(bullets_right):
        draw.text((1010, by0 + 92 + i * 50), b, font=get_font(FONT_MED, 22), fill=(*TEXT_SECONDARY, int(240 * p_bot)))


def render_scene_outro(draw: ImageDraw.ImageDraw, lt: float, dur: float) -> None:
    p1 = ease_out_cubic(lt / 0.55)
    p2 = ease_out_cubic((lt - 0.35) / 0.60)
    p3 = ease_out_cubic((lt - 0.75) / 0.60)

    # Expanding halo
    cx, cy = WIDTH // 2, HEIGHT // 2 - 40
    r = 310 + lt * 35
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(*EMERALD, int(45 * p1)), width=3)
    draw.ellipse([cx - r * 1.4, cy - r * 1.4, cx + r * 1.4, cy + r * 1.4], outline=(*CYAN, int(28 * p1)), width=2)

    draw_pill(
        draw,
        WIDTH / 2.0,
        220 + (1.0 - p1) * 24,
        _l("PRÊT POUR LA PRODUCTION · OPEN SOURCE", "PRODUCTION READY · MIT OPEN SOURCE"),
        get_font(FONT_BOLD, 22),
        EMERALD,
        centered=True,
        alpha=p1,
    )
    draw_centered_text(
        draw,
        304 + (1.0 - p1) * 34,
        _l("Clone. Crée. Publie.", "Clone. Create. Ship."),
        get_font(FONT_BOLD, 108),
        (*TEXT_PRIMARY, int(255 * p1)),
    )
    draw_centered_text(
        draw,
        438 + (1.0 - p1) * 30,
        _l("En toute sécurité post-quantique.", "Secured for the Post-Quantum Era."),
        get_font(FONT_BOLD, 50),
        (*CYAN, int(255 * p1)),
    )

    # Terminal quickstart command box
    cmd = "uv run streamlit run ./webui/Main.py --server.address=127.0.0.1"
    box_w = 1180
    bx0 = (WIDTH - box_w) / 2.0
    by0 = 566 + (1.0 - p2) * 28
    draw.rounded_rectangle(
        [bx0, by0, bx0 + box_w, by0 + 88],
        radius=20,
        fill=(10, 15, 28, int(245 * p2)),
        outline=(*CYAN, int(190 * p2)),
        width=2,
    )
    draw_centered_text(
        draw,
        by0 + 27,
        f"$  {cmd}",
        get_font(FONT_MONO, 25),
        (*EMERALD, int(255 * p2)),
    )

    # Bottom CTA badges
    ctas = [
        ("STAR ON GITHUB", AMBER),
        ("MIT OPEN SOURCE", CYAN),
        (_l("MONEYPRINTERTURBO PRO", "MONEYPRINTERTURBO QUANTUM"), EMERALD),
    ]
    f_cta = get_font(FONT_BOLD, 24)
    ws = [draw.textbbox((0, 0), t, font=f_cta)[2] + 54 for t, _ in ctas]
    gap = 28
    cx_cur = (WIDTH - (sum(ws) + gap * (len(ctas) - 1))) / 2.0
    for (lbl, col), w in zip(ctas, ws):
        draw_pill(draw, cx_cur, 720 + (1.0 - p3) * 24, lbl, f_cta, col, pad_x=27, pad_y=13, alpha=p3)
        cx_cur += w + gap


SCENE_RENDERERS = {
    "hero": render_scene_hero,
    "video_engine": render_scene_video_engine,
    "pipeline_cli": render_scene_pipeline_cli,
    "post_quantum": render_scene_post_quantum,
    "webui_accounts": render_scene_webui_accounts,
    "outro": render_scene_outro,
}


def render_overlay(scene_name: str, local_t: float, scene_dur: float) -> Image.Image:
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    SCENE_RENDERERS[scene_name](draw, local_t, scene_dur)
    return layer


def composite_frame(backdrop_rgb: np.ndarray, global_t: float) -> Image.Image:
    # Find active scene index
    active_idx = len(SCENES) - 1
    for idx, (_, s_start, s_end) in enumerate(SCENES):
        if s_start <= global_t < s_end:
            active_idx = idx
            break

    s_name, s_start, s_end = SCENES[active_idx]
    local_t = global_t - s_start
    scene_dur = s_end - s_start

    canvas = Image.fromarray(backdrop_rgb, mode="RGB").convert("RGBA")

    # Cross-dissolve smoothly with previous scene during the first TRANSITION_SEC
    if active_idx > 0 and local_t < TRANSITION_SEC:
        prev_name, prev_start, prev_end = SCENES[active_idx - 1]
        blend = ease_out_cubic(local_t / TRANSITION_SEC)
        prev_layer = render_overlay(prev_name, prev_end - prev_start, prev_end - prev_start)
        curr_layer = render_overlay(s_name, local_t, scene_dur)
        # Scale alpha channels for smooth crossfade
        p_arr = np.array(prev_layer)
        p_arr[:, :, 3] = (p_arr[:, :, 3].astype(np.float32) * (1.0 - blend)).astype(np.uint8)
        c_arr = np.array(curr_layer)
        c_arr[:, :, 3] = (c_arr[:, :, 3].astype(np.float32) * blend).astype(np.uint8)
        canvas = Image.alpha_composite(canvas, Image.fromarray(p_arr, "RGBA"))
        canvas = Image.alpha_composite(canvas, Image.fromarray(c_arr, "RGBA"))
    else:
        curr_layer = render_overlay(s_name, local_t, scene_dur)
        canvas = Image.alpha_composite(canvas, curr_layer)

    chrome = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw_global_chrome(ImageDraw.Draw(chrome), global_t, active_idx)
    canvas = Image.alpha_composite(canvas, chrome)

    # Gentle fade-to-black during final 0.5s
    if global_t > DURATION - 0.5:
        fade_out = clamp01((DURATION - global_t) / 0.5)
        arr = (np.array(canvas.convert("RGB"), dtype=np.float32) * fade_out).astype(np.uint8)
        return Image.fromarray(arr, mode="RGB")

    return canvas.convert("RGB")


def main() -> None:
    global LANG
    parser = argparse.ArgumentParser(description="Render MoneyPrinterTurbo GitHub promo video.")
    parser.add_argument("--lang", choices=("fr", "en"), default="fr")
    args = parser.parse_args()
    LANG = args.lang

    out_dir = ROOT_DIR / "docs" / "media"
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = "promo-en" if LANG == "en" else "promo-github"
    mp4_path = out_dir / f"{prefix}-1080p.mp4"
    gif_path = out_dir / ("promo-en-preview.gif" if LANG == "en" else "promo-preview.gif")
    poster_path = out_dir / ("promo-en-poster.png" if LANG == "en" else "promo-poster.png")
    inspect_dir = Path(os.environ.get("MPT_PROMO_INSPECT_DIR", "")) if os.environ.get("MPT_PROMO_INSPECT_DIR") else None
    if inspect_dir:
        inspect_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg_bin = utils.get_ffmpeg_binary()
    backdrop = build_base_backdrop()

    # Save hero poster at t=2.6s (fully settled hero lockup)
    poster_img = composite_frame(backdrop, 2.6)
    poster_img.save(poster_path, format="PNG", optimize=True)
    print(f"[promo] saved poster: {poster_path}")

    # Save scene keyframes for visual QA if requested
    if inspect_dir:
        sample_times = [2.6, 8.2, 14.5, 19.2, 24.5, 28.4]
        for idx, st_t in enumerate(sample_times, start=1):
            composite_frame(backdrop, st_t).save(inspect_dir / f"scene_{idx}.png", format="PNG")
        print(f"[promo] saved {len(sample_times)} QA keyframes to {inspect_dir}")

    # Stream raw RGB24 frames directly into FFmpeg + mux -14 LUFS mastered BGM
    has_bgm = os.path.isfile(BGM_PATH)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{WIDTH}x{HEIGHT}",
        "-r",
        str(FPS),
        "-i",
        "-",
    ]
    if has_bgm:
        cmd.extend(["-stream_loop", "-1", "-i", BGM_PATH])

    cmd.extend(
        [
            "-t",
            f"{DURATION:.2f}",
            "-map",
            "0:v:0",
        ]
    )
    if has_bgm:
        cmd.extend(
            [
                "-map",
                "1:a:0",
                "-af",
                f"loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:st=0:d=1.0,afade=t=out:st={DURATION - 2.5:.2f}:d=2.5",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
            ]
        )

    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "21",
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-movflags",
            "+faststart",
            str(mp4_path),
        ]
    )

    print(f"[promo] rendering {TOTAL_FRAMES} frames ({DURATION:.1f}s @ {FPS}fps) -> {mp4_path}")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for frame_idx in range(TOTAL_FRAMES):
            t = frame_idx / float(FPS)
            frame_img = composite_frame(backdrop, t)
            proc.stdin.write(frame_img.tobytes())
        proc.stdin.close()
        _, stderr_bytes = proc.communicate(timeout=300)
    except Exception:
        proc.kill()
        raise

    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg encode failed:\n{stderr_bytes.decode('utf-8', errors='replace')}")

    mp4_mb = mp4_path.stat().st_size / (1024 * 1024)
    print(f"[promo] MP4 ready: {mp4_path} ({mp4_mb:.2f} MB)")

    # Generate lightweight two-pass high-quality GIF teaser (800x450 @ 10fps, 18s highlight or full 30s)
    gif_cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(mp4_path),
        "-vf",
        "fps=10,scale=800:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128:stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=3",
        "-loop",
        "0",
        str(gif_path),
    ]
    subprocess.run(gif_cmd, check=True, capture_output=True)
    gif_mb = gif_path.stat().st_size / (1024 * 1024)
    print(f"[promo] GIF ready: {gif_path} ({gif_mb:.2f} MB)")


if __name__ == "__main__":
    main()
