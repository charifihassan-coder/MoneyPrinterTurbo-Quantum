"""Native ASS/libass subtitle generator with grouped active-word karaoke and platform safe zones."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from app.utils import subtitle_reader

_PUNCTUATION_BREAK_RE = re.compile(r"[.!?;:,。！？；：、]$")


@dataclass(frozen=True)
class SubtitleCue:
    start: float
    end: float
    text: str


def hex_to_ass_color(hex_color: str | None, alpha: int = 0) -> str:
    """Convert ``#RRGGBB`` (or named fallback) into ASS ``&HAABBGGRR`` format."""
    cleaned = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6 or not all(c in "0123456789abcdefABCDEF" for c in cleaned):
        cleaned = "FFFFFF"
    r = cleaned[0:2].upper()
    g = cleaned[2:4].upper()
    b = cleaned[4:6].upper()
    clamped_alpha = max(0, min(255, int(alpha)))
    return f"&H{clamped_alpha:02X}{b}{g}{r}"


def format_ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp ``H:MM:SS.cc`` (centiseconds)."""
    total_cs = max(0, int(round(float(seconds) * 100)))
    hours, rem = divmod(total_cs, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def escape_ass_text(text: str) -> str:
    """Escape ASS control characters while preserving explicit line breaks."""
    escaped = text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")
    escaped = escaped.replace("\r\n", "\n").replace("\r", "\n")
    return escaped.replace("\n", r"\N")


def escape_ffmpeg_filter_path(path: str) -> str:
    """Escape a filesystem path for FFmpeg's ``ass=`` / ``subtitles=`` filter."""
    normalized = os.path.abspath(path).replace("\\", "/")
    # FFmpeg filtergraph escaping: backslash, colon, single quote, brackets.
    normalized = normalized.replace(":", r"\:")
    normalized = normalized.replace("'", r"\'")
    normalized = normalized.replace("[", r"\[")
    normalized = normalized.replace("]", r"\]")
    return normalized


def resolve_safe_zone_layout(
    position: str | None,
    video_width: int,
    video_height: int,
    custom_position: float = 70.0,
) -> tuple[int, int, int, int]:
    """Return ``(alignment, margin_l, margin_r, margin_v)`` in PlayRes pixels.

    Platform safe-zone presets keep subtitles clear of bottom captions/descriptions
    and right-hand action icons on TikTok, Instagram Reels, and YouTube Shorts.
    """
    pos = (position or "bottom").strip().lower()
    base_margin_x = max(24, int(video_width * 0.06))

    if pos == "top":
        return (8, base_margin_x, base_margin_x, max(24, int(video_height * 0.06)))
    if pos == "center":
        return (5, base_margin_x, base_margin_x, 0)
    if pos in ("two_thirds_bottom", "two_thirds", "2/3_bottom"):
        return (8, base_margin_x, base_margin_x, max(24, int(video_height * 0.33)))
    if pos == "tiktok_safe":
        # TikTok UI covers bottom ~28% and right ~16% (like/comment/share rail).
        return (
            2,
            max(36, int(video_width * 0.07)),
            max(48, int(video_width * 0.16)),
            max(48, int(video_height * 0.28)),
        )
    if pos == "reels_safe":
        # Instagram Reels covers bottom ~26% and right ~15%.
        return (
            2,
            max(36, int(video_width * 0.07)),
            max(48, int(video_width * 0.15)),
            max(48, int(video_height * 0.26)),
        )
    if pos == "shorts_safe":
        # YouTube Shorts covers bottom ~24% and right ~14%.
        return (
            2,
            max(36, int(video_width * 0.07)),
            max(44, int(video_width * 0.14)),
            max(44, int(video_height * 0.24)),
        )
    if pos == "custom":
        pct = max(0.0, min(100.0, float(custom_position)))
        if pct <= 50.0:
            return (8, base_margin_x, base_margin_x, max(16, int(video_height * (pct / 100.0))))
        bottom_pct = max(0.0, (100.0 - pct) / 100.0)
        return (2, base_margin_x, base_margin_x, max(16, int(video_height * bottom_pct)))

    # Default bottom placement (legacy 5% from bottom).
    return (2, base_margin_x, base_margin_x, max(24, int(video_height * 0.05)))


def _expand_cue_to_words(cue: SubtitleCue) -> list[SubtitleCue]:
    """Ensure multi-word sentence cues split proportionally into word cues for karaoke."""
    tokens = cue.text.split()
    if len(tokens) <= 1:
        return [cue] if cue.text.strip() else []
    total_duration = max(0.05, cue.end - cue.start)
    weights = [max(1, len(tok)) for tok in tokens]
    total_weight = sum(weights)
    expanded: list[SubtitleCue] = []
    cursor = cue.start
    for idx, (tok, weight) in enumerate(zip(tokens, weights)):
        piece_dur = total_duration * (weight / total_weight)
        end = cue.end if idx == len(tokens) - 1 else min(cue.end, cursor + piece_dur)
        expanded.append(SubtitleCue(start=cursor, end=max(cursor + 0.02, end), text=tok))
        cursor = end
    return expanded


def group_cues_for_karaoke(
    cues: Sequence[SubtitleCue],
    max_words_per_group: int = 4,
    max_gap_seconds: float = 0.6,
) -> list[list[SubtitleCue]]:
    """Group word cues into dynamic 2-5 word short-form caption chunks."""
    word_cues: list[SubtitleCue] = []
    for cue in cues:
        word_cues.extend(_expand_cue_to_words(cue))

    max_words = max(1, int(max_words_per_group))
    groups: list[list[SubtitleCue]] = []
    current: list[SubtitleCue] = []

    for word in word_cues:
        if current:
            gap = word.start - current[-1].end
            prev_ends_sentence = bool(_PUNCTUATION_BREAK_RE.search(current[-1].text))
            if len(current) >= max_words or gap > max_gap_seconds or prev_ends_sentence:
                groups.append(current)
                current = []
        current.append(word)

    if current:
        groups.append(current)
    return groups


def load_srt_cues(subtitle_path: str) -> list[SubtitleCue]:
    raw_items = subtitle_reader.moviepy_subtitles(subtitle_path)
    cues: list[SubtitleCue] = []
    for (start, end), text in raw_items:
        cleaned = (text or "").strip()
        if cleaned and end > start:
            cues.append(SubtitleCue(start=float(start), end=float(end), text=cleaned))
    return cues


def resolve_font_family_name(font_path: str | None) -> str:
    """Resolve a human-readable font family name from a TTF/TTC path for ASS styling."""
    if not font_path:
        return "Arial"
    try:
        from PIL import ImageFont

        font = ImageFont.truetype(font_path, 32)
        family, _ = font.getname()
        if family:
            return family
    except Exception:
        pass
    return os.path.splitext(os.path.basename(font_path))[0] or "Arial"


def generate_ass_content(
    cues: Iterable[SubtitleCue],
    *,
    video_width: int,
    video_height: int,
    font_name: str = "Arial",
    font_size: int = 60,
    text_fore_color: str = "#FFFFFF",
    highlight_color: str = "#FFE600",
    stroke_color: str = "#000000",
    stroke_width: float = 2.0,
    background_color: str | bool | None = False,
    subtitle_position: str = "bottom",
    custom_position: float = 70.0,
    display_mode: str = "sentence",
    animation: str = "none",
    max_words_per_line: int = 4,
    uppercase: bool = False,
    shadow: bool = True,
) -> str:
    """Build a complete ASS v4+ script string ready for FFmpeg ``ass=`` burn-in."""
    cue_list = list(cues)
    alignment, margin_l, margin_r, margin_v = resolve_safe_zone_layout(
        subtitle_position, video_width, video_height, custom_position
    )

    primary_ass = hex_to_ass_color(text_fore_color, alpha=0)
    highlight_ass = hex_to_ass_color(highlight_color, alpha=0)
    outline_ass = hex_to_ass_color(stroke_color, alpha=0)

    has_bg = False
    bg_hex = "#000000"
    if isinstance(background_color, bool):
        has_bg = background_color
    elif isinstance(background_color, str) and background_color.strip():
        has_bg = True
        bg_hex = background_color.strip()

    border_style = 3 if has_bg else 1
    back_ass = hex_to_ass_color(bg_hex, alpha=110 if has_bg else 128)
    outline_px = max(0.0, float(stroke_width))
    shadow_px = 3.0 if (shadow and not has_bg) else 0.0

    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {int(video_width)}",
            f"PlayResY: {int(video_height)}",
            "ScaledBorderAndShadow: yes",
            "WrapStyle: 2",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            (
                f"Style: Default,{font_name},{int(font_size)},{primary_ass},{highlight_ass},"
                f"{outline_ass},{back_ass},-1,0,0,0,100,100,0,0,{border_style},"
                f"{outline_px:.2f},{shadow_px:.1f},{alignment},{margin_l},{margin_r},{margin_v},1"
            ),
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )

    use_pop = animation in ("pop_spring", "spring", "pop")
    pop_tag = r"{\fscx82\fscy82\t(0,110,\fscx108\fscy108)\t(110,180,\fscx100\fscy100)}" if use_pop else ""
    active_pop = r"\fscx110\fscy110\t(0,120,\fscx100\fscy100)" if use_pop else ""

    events: list[str] = []
    if display_mode == "karaoke":
        groups = group_cues_for_karaoke(cue_list, max_words_per_group=max_words_per_line)
        for group in groups:
            for active_idx, active_word in enumerate(group):
                parts: list[str] = []
                for idx, word in enumerate(group):
                    raw_word = word.text.upper() if uppercase else word.text
                    escaped_word = escape_ass_text(raw_word)
                    if idx == active_idx:
                        parts.append(
                            f"{{\\c{highlight_ass}{active_pop}}}{escaped_word}{{\\c{primary_ass}\\fscx100\\fscy100}}"
                        )
                    else:
                        parts.append(escaped_word)
                line_text = " ".join(parts)
                events.append(
                    f"Dialogue: 0,{format_ass_time(active_word.start)},{format_ass_time(active_word.end)},Default,,0,0,0,,{line_text}"
                )
    else:
        for cue in cue_list:
            raw_text = cue.text.upper() if uppercase else cue.text
            escaped = escape_ass_text(raw_text)
            events.append(
                f"Dialogue: 0,{format_ass_time(cue.start)},{format_ass_time(cue.end)},Default,,0,0,0,,{pop_tag}{escaped}"
            )

    return header + "\n" + "\n".join(events) + "\n"


def write_ass_from_srt(
    srt_path: str,
    ass_path: str,
    *,
    video_width: int,
    video_height: int,
    font_path: str | None = None,
    **style_kwargs,
) -> str:
    """Convert an SRT file into a styled ASS file on disk and return *ass_path*."""
    cues = load_srt_cues(srt_path)
    font_family = resolve_font_family_name(font_path)
    content = generate_ass_content(
        cues,
        video_width=video_width,
        video_height=video_height,
        font_name=font_family,
        **style_kwargs,
    )
    os.makedirs(os.path.dirname(os.path.abspath(ass_path)), exist_ok=True)
    with open(ass_path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return ass_path
