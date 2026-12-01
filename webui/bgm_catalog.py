"""Human-readable metadata catalog for built-in background music tracks."""

from __future__ import annotations

import json
import os
from functools import lru_cache

from app.utils import utils


@lru_cache(maxsize=1)
def load_bgm_metadata() -> dict[str, dict[str, str]]:
    meta_path = os.path.join(utils.song_dir(), "metadata.json")
    if not os.path.isfile(meta_path):
        return {}
    try:
        with open(meta_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def format_bgm_display_name(filename: str, ui_language: str = "en") -> str:
    base = os.path.basename(filename or "")
    entry = load_bgm_metadata().get(base)
    if not entry:
        return base
    lang = (ui_language or "en").lower()
    if lang.startswith("fr"):
        title = entry.get("title_fr") or entry.get("title_en") or base
        mood = entry.get("mood_fr") or entry.get("mood_en") or ""
    else:
        title = entry.get("title_en") or base
        mood = entry.get("mood_en") or ""
    return f"{title} [{mood}] ({base})" if mood else f"{title} ({base})"
