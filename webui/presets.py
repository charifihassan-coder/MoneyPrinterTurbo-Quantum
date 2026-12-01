"""Built-in creator templates and local named profile storage for MoneyPrinterTurbo WebUI."""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any

from loguru import logger

from app.utils import utils

BUILTIN_PRESETS: dict[str, dict[str, Any]] = {
    "tiktok_viral": {
        "label_fr": "TikTok / Reels — Viral Dynamique (9:16)",
        "label_en": "TikTok / Reels — Viral Dynamic (9:16)",
        "label_zh": "TikTok / Reels — 爆款动感 (9:16)",
        "description_fr": "Sous-titres karaoke mot actif en zone sûre TikTok, transitions fondues, auto-ducking & -14 LUFS.",
        "description_en": "Karaoke active-word captions in TikTok safe zone, cross-dissolve, auto-ducking & -14 LUFS.",
        "settings": {
            "video_aspect": "9:16",
            "video_fit_mode": "blur_pad",
            "video_transition_mode": "CrossDissolve",
            "video_clip_duration": 3,
            "video_clip_speed": 1.05,
            "image_motion": "ken_burns",
            "subtitle_enabled": True,
            "subtitle_display_mode": "karaoke",
            "subtitle_animation": "pop_spring",
            "subtitle_position": "tiktok_safe",
            "font_name": "BeVietnamPro-Bold.ttf",
            "font_size": 62,
            "text_fore_color": "#FFFFFF",
            "subtitle_highlight_color": "#FFE600",
            "stroke_color": "#000000",
            "stroke_width": 2.5,
            "subtitle_uppercase": True,
            "audio_ducking_enabled": True,
            "audio_loudnorm_enabled": True,
            "bgm_fade_in_seconds": 0.8,
            "progress_bar_enabled": True,
            "script_preset": "viral_hook",
            "target_duration_seconds": 35,
            "video_codec": "auto",
        },
    },
    "youtube_shorts": {
        "label_fr": "YouTube Shorts — Rythme Rapide (9:16)",
        "label_en": "YouTube Shorts — Fast Paced (9:16)",
        "label_zh": "YouTube Shorts — 快节奏短视频 (9:16)",
        "description_fr": "Format liste percutant, karaoke cyan en zone sûre Shorts, transitions glissées, miniature auto.",
        "description_en": "Punchy listicle script, cyan karaoke in Shorts safe zone, smooth-left cuts, auto thumbnail.",
        "settings": {
            "video_aspect": "9:16",
            "video_fit_mode": "cover",
            "video_transition_mode": "SmoothLeft",
            "video_clip_duration": 4,
            "video_clip_speed": 1.0,
            "image_motion": "zoom",
            "subtitle_enabled": True,
            "subtitle_display_mode": "karaoke",
            "subtitle_animation": "pop_spring",
            "subtitle_position": "shorts_safe",
            "font_name": "BeVietnamPro-Bold.ttf",
            "font_size": 58,
            "text_fore_color": "#FFFFFF",
            "subtitle_highlight_color": "#00F5D4",
            "stroke_color": "#000000",
            "stroke_width": 2.0,
            "subtitle_uppercase": False,
            "audio_ducking_enabled": True,
            "audio_loudnorm_enabled": True,
            "bgm_fade_in_seconds": 0.5,
            "progress_bar_enabled": True,
            "generate_thumbnail": True,
            "export_seo_metadata": True,
            "script_preset": "listicle",
            "target_duration_seconds": 45,
            "video_codec": "auto",
        },
    },
    "youtube_explainer": {
        "label_fr": "YouTube — Explicatif Classique (16:9)",
        "label_en": "YouTube — Clean Explainer (16:9)",
        "label_zh": "YouTube — 横屏讲解视频 (16:9)",
        "description_fr": "Format 16:9 cinéma, sous-titres phrases lisibles, mixage broadcast -14 LUFS et pack SEO.",
        "description_en": "Widescreen 16:9 framing, clean sentence captions, broadcast -14 LUFS audio, SEO metadata.",
        "settings": {
            "video_aspect": "16:9",
            "video_fit_mode": "cover",
            "video_transition_mode": "CrossDissolve",
            "video_clip_duration": 5,
            "video_clip_speed": 1.0,
            "image_motion": "ken_burns",
            "subtitle_enabled": True,
            "subtitle_display_mode": "sentence",
            "subtitle_animation": "none",
            "subtitle_position": "bottom",
            "font_name": "BeVietnamPro-Medium.ttf",
            "font_size": 48,
            "text_fore_color": "#FFFFFF",
            "subtitle_highlight_color": "#FFE600",
            "stroke_color": "#000000",
            "stroke_width": 1.5,
            "subtitle_uppercase": False,
            "audio_ducking_enabled": True,
            "audio_loudnorm_enabled": True,
            "bgm_fade_in_seconds": 1.2,
            "progress_bar_enabled": False,
            "generate_thumbnail": True,
            "export_seo_metadata": True,
            "script_preset": "explainer",
            "target_duration_seconds": 90,
            "video_codec": "auto",
        },
    },
    "instagram_feed": {
        "label_fr": "Instagram Feed / Carrousel (4:5)",
        "label_en": "Instagram Feed / Storyteller (4:5)",
        "label_zh": "Instagram 竖版信息流 (4:5)",
        "description_fr": "Ratio 4:5 optimisé fil Instagram, fond flouté blur_pad, narration storytelling et karaoke.",
        "description_en": "4:5 Instagram feed ratio, blurred background pad, storytelling script and karaoke captions.",
        "settings": {
            "video_aspect": "4:5",
            "video_fit_mode": "blur_pad",
            "video_transition_mode": "CrossDissolve",
            "video_clip_duration": 4,
            "video_clip_speed": 1.0,
            "image_motion": "pan_right",
            "subtitle_enabled": True,
            "subtitle_display_mode": "karaoke",
            "subtitle_animation": "pop_spring",
            "subtitle_position": "reels_safe",
            "font_name": "BeVietnamPro-Bold.ttf",
            "font_size": 56,
            "text_fore_color": "#FFFFFF",
            "subtitle_highlight_color": "#FF3B5C",
            "stroke_color": "#000000",
            "stroke_width": 2.0,
            "subtitle_uppercase": False,
            "audio_ducking_enabled": True,
            "audio_loudnorm_enabled": True,
            "bgm_fade_in_seconds": 1.0,
            "progress_bar_enabled": True,
            "script_preset": "storytelling",
            "target_duration_seconds": 30,
            "video_codec": "auto",
        },
    },
}


def profiles_store_path() -> str:
    return os.path.join(utils.storage_dir(create=True), "profiles.json")


def list_user_profiles(store_path: str | None = None) -> dict[str, dict[str, Any]]:
    path = store_path or profiles_store_path()
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {}
        return {
            str(k): v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)
        }
    except (OSError, ValueError) as exc:
        logger.warning(f"failed to load user profiles: {exc}")
        return {}


def _write_profiles_atomic(profiles: dict[str, dict[str, Any]], store_path: str) -> None:
    parent = os.path.dirname(os.path.abspath(store_path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".profiles-", suffix=".json.tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(profiles, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, store_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def save_user_profile(
    name: str,
    settings: dict[str, Any],
    *,
    store_path: str | None = None,
) -> dict[str, dict[str, Any]]:
    cleaned = (name or "").strip()
    if not cleaned:
        raise ValueError("profile name cannot be empty")
    if len(cleaned) > 64:
        raise ValueError("profile name cannot exceed 64 characters")
    path = store_path or profiles_store_path()
    profiles = list_user_profiles(path)
    profiles[cleaned] = dict(settings)
    _write_profiles_atomic(profiles, path)
    return profiles


def delete_user_profile(
    name: str,
    *,
    store_path: str | None = None,
) -> bool:
    path = store_path or profiles_store_path()
    profiles = list_user_profiles(path)
    if name not in profiles:
        return False
    del profiles[name]
    _write_profiles_atomic(profiles, path)
    return True


def preset_label(preset_id: str, ui_language: str) -> str:
    preset = BUILTIN_PRESETS.get(preset_id, {})
    lang = (ui_language or "en").lower()
    if lang.startswith("fr"):
        return preset.get("label_fr") or preset.get("label_en") or preset_id
    if lang.startswith("zh"):
        return preset.get("label_zh") or preset.get("label_en") or preset_id
    return preset.get("label_en") or preset_id
