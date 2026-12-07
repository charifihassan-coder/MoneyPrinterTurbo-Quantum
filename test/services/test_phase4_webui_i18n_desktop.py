"""Phase 4 tests: WebUI Pro features, French 100% i18n parity, BGM catalog, preview, presets, and Desktop fixes."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from streamlit.testing.v1 import AppTest

from app.config import config
from app.services import bgm as bgm_service
from app.services import state as sm
from app.services import version_checker
from app.services import voice
from webui import bgm_catalog, presets, preview, pro_ui

ROOT_DIR = Path(__file__).resolve().parents[2]
WEBUI_MAIN = ROOT_DIR / "webui" / "Main.py"


def _widget_by_key(elements, key):
    return next(
        item
        for item in elements
        if str(getattr(item, "key", "")) == key
        or str(getattr(item, "key", "")).startswith(f"{key}_")
    )


def test_builtin_presets_and_user_profile_persistence(tmp_path):
    assert set(presets.BUILTIN_PRESETS.keys()) >= {
        "tiktok_viral",
        "youtube_shorts",
        "youtube_explainer",
        "instagram_feed",
    }
    assert "TikTok" in presets.preset_label("tiktok_viral", "fr")
    assert "TikTok" in presets.preset_label("tiktok_viral", "en")
    assert "TikTok" in presets.preset_label("tiktok_viral", "zh")

    store = str(tmp_path / "profiles.json")
    assert presets.list_user_profiles(store) == {}

    saved = presets.save_user_profile(
        "My Brand FR",
        {"subtitle_display_mode": "karaoke", "video_aspect": "9:16"},
        store_path=store,
    )
    assert "My Brand FR" in saved
    reloaded = presets.list_user_profiles(store)
    assert reloaded["My Brand FR"]["subtitle_display_mode"] == "karaoke"

    after_delete = presets.delete_user_profile("My Brand FR", store_path=store)
    assert after_delete is True
    assert presets.list_user_profiles(store) == {}


def test_live_subtitle_preview_renders_valid_png_for_all_aspects():
    expected_sizes = {
        "9:16": (270, 480),
        "16:9": (480, 270),
        "1:1": (360, 360),
        "4:5": (320, 400),
    }
    for aspect, expected_dim in expected_sizes.items():
        png_bytes = preview.render_subtitle_preview_bytes(
            video_aspect=aspect,
            font_name="BeVietnamPro-Bold.ttf",
            font_size=60,
            text_fore_color="#FFFFFF",
            highlight_color="#FFE600",
            stroke_color="#000000",
            stroke_width=2.0,
            background_color="#000000",
            rounded_background=True,
            subtitle_position="tiktok_safe",
            display_mode="karaoke",
            uppercase=True,
            show_safe_zones=True,
            progress_bar_enabled=True,
            progress_bar_color="#FF3B5C",
            hook_title_text="3 Secrets IA",
            sample_text="Boostez vos vidéos IA",
        )
        assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
        with Image.open(io.BytesIO(png_bytes)) as img:
            assert img.size == expected_dim


def test_bgm_catalog_covers_all_builtin_songs_in_fr_and_en():
    bgm_catalog.load_bgm_metadata.cache_clear()
    builtin_files = [Path(p).name for p in bgm_service.list_builtin_bgm_files()]
    assert len(builtin_files) >= 29

    metadata = bgm_catalog.load_bgm_metadata()
    for fname in builtin_files:
        assert fname in metadata, f"Missing metadata for built-in BGM: {fname}"
        fr_label = bgm_catalog.format_bgm_display_name(fname, "fr")
        en_label = bgm_catalog.format_bgm_display_name(fname, "en")
        assert fname in fr_label and "[" in fr_label
        assert fname in en_label and "[" in en_label


def test_french_i18n_parity_and_quality_fixes():
    en_data = json.loads((ROOT_DIR / "webui/i18n/en.json").read_text(encoding="utf-8"))
    fr_data = json.loads((ROOT_DIR / "webui/i18n/fr.json").read_text(encoding="utf-8"))
    en_tr = en_data["Translation"]
    fr_tr = fr_data["Translation"]

    assert set(fr_tr.keys()) == set(en_tr.keys())
    # Key quality regressions we explicitly fixed in fr.json:
    assert "Parallélisme" in fr_tr["Material Concurrency"]
    assert "Parallélisme" in fr_tr["Clip Rendering Concurrency"]
    assert "point de terminaison" in fr_tr["Volcano Engine Seedance Model"].lower()
    assert "\\n\\n" not in fr_tr["Video Script Help"]
    assert fr_tr["llm_provider_tips.openai"] != en_tr["llm_provider_tips.openai"]
    assert fr_tr["tts_provider_tips.azure-tts-v2"] != en_tr["tts_provider_tips.azure-tts-v2"]


def test_pro_ui_french_webui_renders_presets_preview_and_auth_gate(tmp_path):
    test_app = dict(config.app, video_source="pexels", llm_provider="openai")
    test_ui = dict(
        config.ui,
        language="fr",
        voice_mode="none",
        access_password="secret-studio-pass",
    )
    with (
        patch.object(config, "app", test_app),
        patch.object(config, "ui", test_ui),
        patch.object(config, "try_save_config", return_value=True),
        patch.object(sm.state, "get_all_tasks", return_value=([], 0)),
        patch.object(
            version_checker,
            "poll_available_update",
            return_value=version_checker.UpdateCheckSnapshot(complete=True),
        ),
        patch("app.utils.utils.task_dir", return_value=str(tmp_path)),
    ):
        app = AppTest.from_file(str(WEBUI_MAIN), default_timeout=60)
        app.session_state["ui_language"] = "fr"
        app.run()
        assert not app.exception
        # Auth gate must block the main page until unlocked.
        assert any(
            getattr(w, "key", "") == "mpt_webui_password_input" for w in app.text_input
        )
        assert not any(
            str(getattr(w, "key", "")).startswith("subtitle_display_mode_select")
            for w in app.selectbox
        )

        # Wrong password keeps it locked and shows an error.
        _widget_by_key(app.text_input, "mpt_webui_password_input").set_value("wrong")
        _widget_by_key(app.button, "mpt_webui_unlock_btn").click().run()
        assert len(app.error) >= 1

        # Correct password unlocks the full French WebUI with Pro Studio + Karaoke + Safe Zones.
        _widget_by_key(app.text_input, "mpt_webui_password_input").set_value(
            "secret-studio-pass"
        )
        _widget_by_key(app.button, "mpt_webui_unlock_btn").click().run()
        assert not app.exception

        sub_mode = _widget_by_key(app.selectbox, "subtitle_display_mode_select")
        assert pro_ui.t("fr", "display_karaoke") in sub_mode.options

        sub_pos = _widget_by_key(app.selectbox, "subtitle_position_select")
        assert pro_ui.t("fr", "pos_tiktok_safe") in sub_pos.options
        assert pro_ui.t("fr", "pos_reels_safe") in sub_pos.options
        assert pro_ui.t("fr", "pos_shorts_safe") in sub_pos.options

        fit_select = _widget_by_key(app.selectbox, "video_fit_mode_select")
        assert any("Blur Pad" in opt for opt in fit_select.options)

        # Applying a 1-click preset works without errors.
        _widget_by_key(app.selectbox, "pro_preset_selector").select(
            "builtin:tiktok_viral"
        ).run()
        _widget_by_key(app.button, "pro_preset_apply_btn").click().run()
        assert not app.exception
        assert test_ui.get("subtitle_display_mode") == "karaoke"
        assert test_ui.get("subtitle_position") == "tiktok_safe"
        assert test_ui.get("video_fit_mode") == "blur_pad"
        assert test_ui.get("audio_ducking_enabled") is True
        assert test_ui.get("audio_loudnorm_enabled") is True
        assert test_ui.get("script_preset") == "viral_hook"

        # Clicking an instant top Quick-Start preset button applies immediately in 1 click.
        _widget_by_key(app.button, "quick_preset_btn_youtube_shorts").click().run()
        assert not app.exception
        assert test_ui.get("subtitle_position") == "shorts_safe"
        assert test_ui.get("script_preset") == "listicle"


def test_claude_code_cli_path_is_locked_in_settings_by_default(monkeypatch):
    monkeypatch.delenv("MPT_ALLOW_CUSTOM_CLAUDE_CLI", raising=False)
    test_app = dict(config.app, llm_provider="claude_code", claude_code_cli_path="claude")
    test_ui = dict(config.ui, language="fr", voice_mode="none", access_password="")
    with (
        patch.object(config, "app", test_app),
        patch.object(config, "ui", test_ui),
        patch.object(config, "try_save_config", return_value=True),
        patch.object(voice, "get_all_azure_voices", return_value=["fr-FR-DeniseNeural-Female"]),
    ):
        app = AppTest.from_file(str(WEBUI_MAIN), default_timeout=60)
        app.session_state["ui_language"] = "fr"
        app.session_state["settings_dialog_open"] = True
        app.session_state["settings_dialog_target_tab"] = "llm"
        app.run()
        assert not app.exception
        cli_input = _widget_by_key(app.text_input, "claude_code_cli_path_input")
        assert cli_input.disabled is True
        # French LLM tips are also rendered in settings!
        assert any("Claude" in str(item.value) for item in app.info)


def test_desktop_tauri_linux_browser_and_localization_fixes():
    main_rs = (ROOT_DIR / "desktop/src-tauri/src/main.rs").read_text(encoding="utf-8")
    windows_rs = (ROOT_DIR / "desktop/src-tauri/src/windows.rs").read_text(encoding="utf-8")
    startup_js = (ROOT_DIR / "desktop/ui/startup.js").read_text(encoding="utf-8")

    # Linux uses xdg-open instead of macOS-only /usr/bin/open.
    assert 'cfg(target_os = "macos")' in main_rs
    assert '"xdg-open"' in main_rs
    # Startup error and exit dialogs are localized in FR/EN/ZH.
    assert "Échec du démarrage" in main_rs
    assert "Quitter MoneyPrinterTurbo" in windows_rs
    assert "Chargement de l'espace vidéo" in startup_js
