"""Modular Pro UI components for MoneyPrinterTurbo WebUI.

Provides:
- Optional WebUI password authentication gate
- 1-click Creator Preset bar & named local profile manager
- Pro creative options (script presets, audio mastering, creator overlays, karaoke controls)
- Real-time Pillow subtitle & social safe-zone preview panel
- Compact pre-flight summary strip above Generate Video
"""

from __future__ import annotations

import csv
import html
import io
import json
import os
import secrets
from typing import Any

import streamlit as st

from app.config import config
from app.services import accounts as account_service
from app.utils import pqc_crypto
from webui import presets, preview

_STRINGS: dict[str, dict[str, str]] = {
    "fr": {
        "auth_title": "Accès protégé — MoneyPrinterTurbo",
        "auth_prompt": "Mot de passe d'accès WebUI",
        "auth_submit": "Déverrouiller",
        "auth_error": "Mot de passe incorrect.",
        "preset_bar_title": "Modèles créateur & profils",
        "preset_select": "Préréglage rapide",
        "preset_apply": "Appliquer",
        "preset_applied": "Préréglage « {name} » appliqué !",
        "profile_save_name": "Nom du profil local",
        "profile_save_btn": "Enregistrer le profil",
        "profile_saved": "Profil « {name} » enregistré.",
        "profile_delete_btn": "Supprimer",
        "profile_deleted": "Profil « {name} » supprimé.",
        "preview_title": "Aperçu en direct & zones sûres",
        "preview_safe_zones": "Afficher les zones sûres (TikTok / Reels / Shorts)",
        "preview_sample": "Texte d'aperçu",
        "pro_studio_expander": "Studio Pro : Narration, Audio Mastering & Overlays",
        "script_preset": "Structure narrative IA",
        "target_duration": "Durée cible (secondes, 0 = auto)",
        "audio_ducking": "Auto-ducking BGM sous la voix (FFmpeg)",
        "audio_loudnorm": "Normalisation Broadcast -14 LUFS + Limiteur",
        "bgm_fade_in": "Fondu d'entrée BGM (s)",
        "karaoke_highlight": "Couleur mot actif (Karaoke)",
        "karaoke_words": "Mots par ligne (Karaoke)",
        "subtitle_uppercase": "Sous-titres en MAJUSCULES",
        "hook_title": "Bannière d'accroche / Hook (2,5 s)",
        "progress_bar": "Barre de progression de rétention",
        "progress_bar_color": "Couleur barre de progression",
        "gen_thumbnail": "Générer une miniature (cover-1.jpg)",
        "export_seo": "Exporter le pack SEO (metadata.json)",
        "preflight_title": "Résumé pré-rendu",
        "preset_none": "— Choisir un modèle —",
        "script_preset_none": "Standard",
        "script_preset_viral_hook": "Viral (Hook 3s → Corps → CTA)",
        "script_preset_explainer": "Explicatif structuré (3 points)",
        "script_preset_storytelling": "Storytelling immersif",
        "script_preset_listicle": "Liste / Top conseils",
        "script_preset_news_flash": "Flash Actu percutant",
        "task_search": "Rechercher dans l'historique (sujet ou ID)...",
        "voice_filter_by_lang": "Filtrer les voix selon la langue du script",
        "claude_cli_locked_help": "Verrouillé par sécurité (définissez MPT_ALLOW_CUSTOM_CLAUDE_CLI=true pour personnaliser).",
        "image_motion_zoom_out": "Dézoom lent",
        "image_motion_pan_left": "Panoramique gauche",
        "image_motion_pan_right": "Panoramique droite",
        "image_motion_ken_burns": "Ken Burns (Auto)",
        "pos_tiktok_safe": "Zone sûre TikTok",
        "pos_reels_safe": "Zone sûre Reels",
        "pos_shorts_safe": "Zone sûre Shorts",
        "display_karaoke": "Karaoke (mot actif en surbrillance)",
        "accounts_expander": "Comptes locaux & Création auto",
        "accounts_tab_auto": "Création auto en lot",
        "accounts_tab_single": "Créer un compte",
        "accounts_tab_manage": "Gérer les comptes ({count})",
        "accounts_prefix": "Préfixe d'identifiant",
        "accounts_count": "Nombre de comptes",
        "accounts_role": "Rôle",
        "accounts_email_domain": "Domaine email (optionnel)",
        "accounts_auto_btn": "Créer automatiquement",
        "accounts_created_ok": "{count} compte(s) créé(s) avec succès ! Enregistrez ces identifiants maintenant (affichés une seule fois).",
        "accounts_download_json": "Télécharger identifiants (JSON)",
        "accounts_download_csv": "Télécharger identifiants (CSV)",
        "accounts_download_pqc": "Coffre chiffré PQC (ML-KEM-768)",
        "pqc_badge_ready": "Post-Quantique actif · {openssl} · ML-KEM-768 + ML-DSA-65 + SHA3-512",
        "pqc_badge_partial": "Post-Quantique partiel · {openssl}",
        "accounts_username": "Nom d'utilisateur",
        "accounts_email": "Email (optionnel)",
        "accounts_password_opt": "Mot de passe (vide = généré automatiquement)",
        "accounts_create_btn": "Créer le compte",
        "accounts_none": "Aucun compte local pour le moment. Utilisez l'onglet « Création auto » pour en générer.",
        "accounts_rotate_key": "Nouvelle clé API",
        "accounts_rotated_ok": "Nouvelle clé API générée pour « {user} » (affichée une seule fois) :",
        "accounts_disable": "Désactiver",
        "accounts_enable": "Activer",
        "accounts_delete": "Supprimer",
        "accounts_require_login": "Exiger une connexion par compte local sur le WebUI",
        "accounts_login_user": "Nom d'utilisateur ou email",
        "accounts_login_pass": "Mot de passe du compte",
        "accounts_login_btn": "Se connecter",
        "accounts_login_err": "Identifiant ou mot de passe invalide.",
        "accounts_signed_in_as": "Connecté en tant que **{user}** ({role})",
        "accounts_sign_out": "Déconnexion",
        "quickstart_heading": "Démarrage rapide — Choisissez un format",
        "quickstart_pqc_pill": "Post-Quantique actif · ML-KEM-768 + ML-DSA-65",
        "quick_btn_tiktok_viral": "TikTok / Reels · 9:16",
        "quick_btn_youtube_shorts": "YouTube Shorts · 9:16",
        "quick_btn_youtube_explainer": "YouTube Studio · 16:9",
        "quick_btn_instagram_feed": "Instagram Feed · 4:5",
        "auth_subtitle": "Authentifiez-vous pour accéder à votre studio vidéo local.",
    },
    "en": {
        "auth_title": "Protected Workspace — MoneyPrinterTurbo",
        "auth_prompt": "WebUI Access Password",
        "auth_submit": "Unlock",
        "auth_error": "Incorrect password.",
        "preset_bar_title": "Creator Templates & Profiles",
        "preset_select": "Quick Preset",
        "preset_apply": "Apply",
        "preset_applied": "Applied preset “{name}”!",
        "profile_save_name": "Local profile name",
        "profile_save_btn": "Save Profile",
        "profile_saved": "Saved profile “{name}”.",
        "profile_delete_btn": "Delete",
        "profile_deleted": "Deleted profile “{name}”.",
        "preview_title": "Live Subtitle & Safe-Zone Preview",
        "preview_safe_zones": "Show platform safe zones (TikTok / Reels / Shorts)",
        "preview_sample": "Preview caption",
        "pro_studio_expander": "Pro Studio: Script Preset, Audio Mastering & Overlays",
        "script_preset": "AI Narrative Preset",
        "target_duration": "Target duration (seconds, 0 = auto)",
        "audio_ducking": "Auto-duck BGM under voice (FFmpeg)",
        "audio_loudnorm": "Broadcast Loudness -14 LUFS + Limiter",
        "bgm_fade_in": "BGM fade-in (s)",
        "karaoke_highlight": "Active-word highlight color (Karaoke)",
        "karaoke_words": "Max words per line (Karaoke)",
        "subtitle_uppercase": "UPPERCASE subtitles",
        "hook_title": "Opening Hook Title Banner (2.5s)",
        "progress_bar": "Retention progress bar",
        "progress_bar_color": "Progress bar color",
        "gen_thumbnail": "Generate cover thumbnail (cover-1.jpg)",
        "export_seo": "Export SEO metadata bundle (metadata.json)",
        "preflight_title": "Pre-flight summary",
        "preset_none": "— Select a template —",
        "script_preset_none": "Default",
        "script_preset_viral_hook": "Viral (3s Hook → Body → CTA)",
        "script_preset_explainer": "Structured Explainer (3 points)",
        "script_preset_storytelling": "Storytelling Arc",
        "script_preset_listicle": "Fast Listicle / Top Tips",
        "script_preset_news_flash": "Breaking News Brief",
        "task_search": "Search task history (subject or ID)...",
        "voice_filter_by_lang": "Filter voices by script language",
        "claude_cli_locked_help": "Locked for security (set MPT_ALLOW_CUSTOM_CLAUDE_CLI=true to customize).",
        "image_motion_zoom_out": "Slow Zoom Out",
        "image_motion_pan_left": "Pan Left",
        "image_motion_pan_right": "Pan Right",
        "image_motion_ken_burns": "Ken Burns (Auto)",
        "pos_tiktok_safe": "TikTok Safe Zone",
        "pos_reels_safe": "Reels Safe Zone",
        "pos_shorts_safe": "Shorts Safe Zone",
        "display_karaoke": "Karaoke (Active-Word Highlight)",
        "accounts_expander": "Local Accounts & Auto-Provisioning",
        "accounts_tab_auto": "Auto-Create Batch",
        "accounts_tab_single": "Create Single Account",
        "accounts_tab_manage": "Manage Accounts ({count})",
        "accounts_prefix": "Username prefix",
        "accounts_count": "Number of accounts",
        "accounts_role": "Role",
        "accounts_email_domain": "Email domain (optional)",
        "accounts_auto_btn": "Auto-Create Accounts",
        "accounts_created_ok": "Created {count} account(s)! Save these credentials now (shown once only).",
        "accounts_download_json": "Download Credentials (JSON)",
        "accounts_download_csv": "Download Credentials (CSV)",
        "accounts_download_pqc": "Encrypted PQC Vault (ML-KEM-768)",
        "pqc_badge_ready": "Post-Quantum Ready · {openssl} · ML-KEM-768 + ML-DSA-65 + SHA3-512",
        "pqc_badge_partial": "Partial Post-Quantum · {openssl}",
        "accounts_username": "Username",
        "accounts_email": "Email (optional)",
        "accounts_password_opt": "Password (blank = auto-generate)",
        "accounts_create_btn": "Create Account",
        "accounts_none": "No local accounts yet. Use the Auto-Create tab to provision accounts.",
        "accounts_rotate_key": "Rotate API Key",
        "accounts_rotated_ok": "Rotated API key for “{user}” (shown once only):",
        "accounts_disable": "Disable",
        "accounts_enable": "Enable",
        "accounts_delete": "Delete",
        "accounts_require_login": "Require local account login for WebUI",
        "accounts_login_user": "Username or email",
        "accounts_login_pass": "Account password",
        "accounts_login_btn": "Sign In",
        "accounts_login_err": "Invalid username or password.",
        "accounts_signed_in_as": "Signed in as **{user}** ({role})",
        "accounts_sign_out": "Sign Out",
        "quickstart_heading": "Quick Start — Choose a format",
        "quickstart_pqc_pill": "Post-Quantum Ready · ML-KEM-768 + ML-DSA-65",
        "quick_btn_tiktok_viral": "TikTok / Reels · 9:16",
        "quick_btn_youtube_shorts": "YouTube Shorts · 9:16",
        "quick_btn_youtube_explainer": "YouTube Studio · 16:9",
        "quick_btn_instagram_feed": "Instagram Feed · 4:5",
        "auth_subtitle": "Sign in to unlock your local AI video studio.",
    },
    "zh": {
        "auth_title": "受保护的工作台 — MoneyPrinterTurbo",
        "auth_prompt": "WebUI 访问密码",
        "auth_submit": "解锁",
        "auth_error": "密码错误。",
        "preset_bar_title": "创作模板与本地配置集",
        "preset_select": "快捷模板",
        "preset_apply": "应用",
        "preset_applied": "已应用模板「{name}」",
        "profile_save_name": "本地配置集名称",
        "profile_save_btn": "保存配置集",
        "profile_saved": "已保存配置集「{name}」",
        "profile_delete_btn": "删除",
        "profile_deleted": "已删除配置集「{name}」",
        "preview_title": "字幕实时预览与安全区",
        "preview_safe_zones": "显示短视频平台安全区 (TikTok / Reels / Shorts)",
        "preview_sample": "预览文案",
        "pro_studio_expander": "Pro 增强：脚本结构、母带音频与创意叠加",
        "script_preset": "AI 脚本叙事模板",
        "target_duration": "目标口播时长（秒，0 为自动）",
        "audio_ducking": "人声自动闪避背景音乐 (FFmpeg)",
        "audio_loudnorm": "广播级响度标准化 -14 LUFS + 限幅器",
        "bgm_fade_in": "BGM 淡入时长（秒）",
        "karaoke_highlight": "卡拉 OK 高亮词颜色",
        "karaoke_words": "每行最大词数（卡拉 OK）",
        "subtitle_uppercase": "字幕全大写",
        "hook_title": "开场吸睛标题条 (2.5秒)",
        "progress_bar": "底部播放进度条",
        "progress_bar_color": "进度条颜色",
        "gen_thumbnail": "自动生成封面图 (cover-1.jpg)",
        "export_seo": "导出平台 SEO 元数据 (metadata.json)",
        "preflight_title": "生成前总览",
        "preset_none": "— 选择创作模板 —",
        "script_preset_none": "默认",
        "script_preset_viral_hook": "爆款结构（3秒钩子 → 干货 → 引导）",
        "script_preset_explainer": "清晰讲解（3个核心要点）",
        "script_preset_storytelling": "故事叙事弧",
        "script_preset_listicle": "快节奏清单 / 技巧盘点",
        "script_preset_news_flash": "热点快讯播报",
        "task_search": "搜索历史任务（主题或 ID）...",
        "voice_filter_by_lang": "按脚本语言筛选配音",
        "claude_cli_locked_help": "为安全起见已锁定（设置 MPT_ALLOW_CUSTOM_CLAUDE_CLI=true 可自定义）。",
        "image_motion_zoom_out": "缓慢缩小",
        "image_motion_pan_left": "向左平移",
        "image_motion_pan_right": "向右平移",
        "image_motion_ken_burns": "Ken Burns（自动）",
        "pos_tiktok_safe": "TikTok 安全区",
        "pos_reels_safe": "Reels 安全区",
        "pos_shorts_safe": "Shorts 安全区",
        "display_karaoke": "卡拉 OK（当前词高亮）",
        "accounts_expander": "本地账号与自动批量创建",
        "accounts_tab_auto": "自动批量创建",
        "accounts_tab_single": "创建单个账号",
        "accounts_tab_manage": "管理账号 ({count})",
        "accounts_prefix": "用户名前缀",
        "accounts_count": "账号数量",
        "accounts_role": "角色",
        "accounts_email_domain": "邮箱域名（可选）",
        "accounts_auto_btn": "自动创建账号",
        "accounts_created_ok": "已成功创建 {count} 个账号！请立即保存以下凭据（仅显示一次）。",
        "accounts_download_json": "下载凭据 (JSON)",
        "accounts_download_csv": "下载凭据 (CSV)",
        "accounts_download_pqc": "后量子加密保险箱 (ML-KEM-768)",
        "pqc_badge_ready": "后量子加密就绪 · {openssl} · ML-KEM-768 + ML-DSA-65 + SHA3-512",
        "pqc_badge_partial": "后量子部分支持 · {openssl}",
        "accounts_username": "用户名",
        "accounts_email": "邮箱（可选）",
        "accounts_password_opt": "密码（留空则自动生成强密码）",
        "accounts_create_btn": "创建账号",
        "accounts_none": "暂无本地账号，可在「自动批量创建」中快速生成。",
        "accounts_rotate_key": "轮换 API 密钥",
        "accounts_rotated_ok": "已为「{user}」生成新 API 密钥（仅显示一次）：",
        "accounts_disable": "停用",
        "accounts_enable": "启用",
        "accounts_delete": "删除",
        "accounts_require_login": "启用 WebUI 本地账号登录保护",
        "accounts_login_user": "用户名或邮箱",
        "accounts_login_pass": "账号密码",
        "accounts_login_btn": "登录",
        "accounts_login_err": "用户名或密码无效。",
        "accounts_signed_in_as": "当前账号：**{user}** ({role})",
        "accounts_sign_out": "退出登录",
        "quickstart_heading": "快速开始 — 选择视频格式",
        "quickstart_pqc_pill": "后量子加密就绪 · ML-KEM-768 + ML-DSA-65",
        "quick_btn_tiktok_viral": "TikTok / Reels · 9:16",
        "quick_btn_youtube_shorts": "YouTube Shorts · 9:16",
        "quick_btn_youtube_explainer": "YouTube 横屏 · 16:9",
        "quick_btn_instagram_feed": "Instagram 信息流 · 4:5",
        "auth_subtitle": "请登录以访问您的本地 AI 视频创作工作台。",
    },
}


def t(ui_language: str, key: str, **kwargs: Any) -> str:
    lang = (ui_language or "en").lower()
    bucket = (
        _STRINGS["fr"]
        if lang.startswith("fr")
        else (_STRINGS["zh"] if lang.startswith("zh") else _STRINGS["en"])
    )
    template = bucket.get(key) or _STRINGS["en"].get(key, key)
    return template.format(**kwargs) if kwargs else template


def _accounts_auth_is_enabled() -> bool:
    env_flag = os.getenv("MPT_ACCOUNTS_AUTH")
    if env_flag is not None:
        return env_flag.strip().lower() in {"1", "true", "yes", "on"}
    return bool(config.ui.get("accounts_auth_enabled", False))


def render_step_header(step_num: int, title: str) -> None:
    """Render an Apple HIG Studio card header (01..04)."""
    idx = max(1, min(4, int(step_num)))
    safe_title = html.escape(str(title))
    st.markdown(
        f'<div class="mpt-step-header">'
        f'<span class="mpt-step-num mpt-step-num--{idx}">0{idx}</span>'
        f'<span class="mpt-step-title">{safe_title}</span>'
        f"</div>",
        unsafe_allow_html=True,
    )


def render_webui_auth_gate(ui_language: str) -> bool:
    """Enforce optional WebUI protection via workspace password and/or local SQLite accounts.

    Returns True when access is granted; otherwise renders a login form and calls ``st.stop()``.
    """
    configured_pw = str(config.ui.get("access_password", "") or "").strip()
    accounts_auth = _accounts_auth_is_enabled() and (
        account_service.get_account_store().count_accounts(active_only=True) > 0
    )
    if not configured_pw and not accounts_auth:
        return True
    if st.session_state.get("mpt_webui_authenticated") is True:
        return True

    st.markdown(
        f'<div class="mpt-auth-hero">'
        f'<span class="mpt-brand__quantum-pill" style="margin-bottom:0.65rem;">Quantum Studio</span>'
        f'<h2>{html.escape(t(ui_language, "auth_title"))}</h2>'
        f'<p>{html.escape(t(ui_language, "auth_subtitle"))}</p>'
        f"</div>",
        unsafe_allow_html=True,
    )

    if accounts_auth and not configured_pw:
        username = st.text_input(
            t(ui_language, "accounts_login_user"),
            key="mpt_webui_account_user_input",
        )
        password = st.text_input(
            t(ui_language, "accounts_login_pass"),
            type="password",
            key="mpt_webui_account_pass_input",
        )
        if st.button(
            t(ui_language, "accounts_login_btn"),
            type="primary",
            key="mpt_webui_account_login_btn",
        ):
            record = account_service.get_account_store().authenticate(username, password)
            if record is not None:
                st.session_state["mpt_webui_authenticated"] = True
                st.session_state["mpt_webui_account"] = record.to_dict()
                st.rerun()
            else:
                st.error(t(ui_language, "accounts_login_err"))
        st.stop()
        return False

    entered = st.text_input(
        t(ui_language, "auth_prompt"),
        type="password",
        key="mpt_webui_password_input",
    )
    if st.button(t(ui_language, "auth_submit"), type="primary", key="mpt_webui_unlock_btn"):
        if secrets.compare_digest(entered.encode("utf-8"), configured_pw.encode("utf-8")):
            st.session_state["mpt_webui_authenticated"] = True
            st.rerun()
        else:
            st.error(t(ui_language, "auth_error"))

    if accounts_auth:
        st.divider()
        username = st.text_input(
            t(ui_language, "accounts_login_user"),
            key="mpt_webui_account_user_input",
        )
        password = st.text_input(
            t(ui_language, "accounts_login_pass"),
            type="password",
            key="mpt_webui_account_pass_input",
        )
        if st.button(
            t(ui_language, "accounts_login_btn"),
            key="mpt_webui_account_login_btn",
        ):
            record = account_service.get_account_store().authenticate(username, password)
            if record is not None:
                st.session_state["mpt_webui_authenticated"] = True
                st.session_state["mpt_webui_account"] = record.to_dict()
                st.rerun()
            else:
                st.error(t(ui_language, "accounts_login_err"))

    st.stop()
    return False


def _credentials_to_csv(rows: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    fields = ["account_id", "username", "email", "role", "password", "api_key", "workspace_dir"]
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def render_accounts_panel(ui_language: str, set_runtime_config) -> None:
    """Render collapsible Local Accounts & Auto-Provisioning panel inside WebUI."""
    store = account_service.get_account_store()
    existing = store.list_accounts(include_inactive=True)

    current_user = st.session_state.get("mpt_webui_account")
    if isinstance(current_user, dict) and current_user.get("username"):
        bar_c1, bar_c2 = st.columns([6, 1])
        bar_c1.caption(
            "👤 "
            + t(
                ui_language,
                "accounts_signed_in_as",
                user=current_user["username"],
                role=current_user.get("role", "creator"),
            )
        )
        if bar_c2.button(
            t(ui_language, "accounts_sign_out"),
            key="acct_sign_out_btn",
            width="stretch",
        ):
            st.session_state["mpt_webui_authenticated"] = False
            st.session_state.pop("mpt_webui_account", None)
            st.rerun()

    with st.expander(t(ui_language, "accounts_expander"), expanded=False):
        tab_auto, tab_single, tab_manage = st.tabs(
            [
                t(ui_language, "accounts_tab_auto"),
                t(ui_language, "accounts_tab_single"),
                t(ui_language, "accounts_tab_manage", count=len(existing)),
            ]
        )

        with tab_auto:
            c1, c2, c3, c4 = st.columns([2, 1, 1.2, 2])
            prefix = c1.text_input(
                t(ui_language, "accounts_prefix"),
                value="creator",
                key="acct_auto_prefix",
            )
            count = int(
                c2.number_input(
                    t(ui_language, "accounts_count"),
                    min_value=1,
                    max_value=20,
                    value=3,
                    step=1,
                    key="acct_auto_count",
                )
            )
            role = c3.selectbox(
                t(ui_language, "accounts_role"),
                options=["creator", "admin", "viewer"],
                key="acct_auto_role",
            )
            email_domain = c4.text_input(
                t(ui_language, "accounts_email_domain"),
                placeholder="studio.local",
                key="acct_auto_email_domain",
            )

            if st.button(
                t(ui_language, "accounts_auto_btn"),
                type="primary",
                key="acct_auto_create_btn",
            ):
                try:
                    created = store.auto_create_accounts(
                        count=count,
                        prefix=prefix,
                        role=role,
                        email_domain=email_domain,
                    )
                    st.session_state["acct_last_created_bundle"] = created
                    st.toast(t(ui_language, "accounts_created_ok", count=len(created)))
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

            last_bundle = st.session_state.get("acct_last_created_bundle")
            if isinstance(last_bundle, list) and last_bundle:
                st.success(t(ui_language, "accounts_created_ok", count=len(last_bundle)))
                st.dataframe(
                    [
                        {
                            "username": row["username"],
                            "role": row["role"],
                            "email": row.get("email", ""),
                            "password": row["password"],
                            "api_key": row["api_key"],
                        }
                        for row in last_bundle
                    ],
                    hide_index=True,
                )
                dl1, dl2, dl3 = st.columns(3)
                dl1.download_button(
                    t(ui_language, "accounts_download_json"),
                    data=json.dumps(last_bundle, ensure_ascii=False, indent=2),
                    file_name="mpt-accounts-credentials.json",
                    mime="application/json",
                    key="acct_dl_json_btn",
                    width="stretch",
                )
                dl2.download_button(
                    t(ui_language, "accounts_download_csv"),
                    data=_credentials_to_csv(last_bundle),
                    file_name="mpt-accounts-credentials.csv",
                    mime="text/csv",
                    key="acct_dl_csv_btn",
                    width="stretch",
                )
                pqc_status = pqc_crypto.get_pqc_status()
                if pqc_status.get("algorithms", {}).get("ml_kem_768"):
                    sealed_env = pqc_crypto.get_pqc_keystore().seal_bytes(
                        json.dumps(last_bundle, ensure_ascii=False, indent=2).encode("utf-8"),
                        context="mpt-accounts-webui-export",
                    )
                    dl3.download_button(
                        t(ui_language, "accounts_download_pqc"),
                        data=json.dumps(sealed_env, ensure_ascii=False, indent=2),
                        file_name="mpt-accounts-vault.pqc.json",
                        mime="application/json",
                        key="acct_dl_pqc_btn",
                        width="stretch",
                    )

        with tab_single:
            s1, s2 = st.columns(2)
            new_user = s1.text_input(
                t(ui_language, "accounts_username"),
                placeholder="alice.studio",
                key="acct_single_username",
            )
            new_email = s2.text_input(
                t(ui_language, "accounts_email"),
                placeholder="alice@studio.local",
                key="acct_single_email",
            )
            s3, s4 = st.columns(2)
            new_pass = s3.text_input(
                t(ui_language, "accounts_password_opt"),
                type="password",
                key="acct_single_password",
            )
            new_role = s4.selectbox(
                t(ui_language, "accounts_role"),
                options=["creator", "admin", "viewer"],
                key="acct_single_role",
            )
            if st.button(
                t(ui_language, "accounts_create_btn"),
                key="acct_single_create_btn",
                disabled=not (new_user or "").strip(),
            ):
                try:
                    record, creds = store.create_account(
                        new_user,
                        password=new_pass or None,
                        email=new_email,
                        role=new_role,
                    )
                    st.session_state["acct_last_created_bundle"] = [
                        {**record.to_dict(), **creds}
                    ]
                    st.toast(t(ui_language, "accounts_created_ok", count=1))
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

        with tab_manage:
            rotated = st.session_state.pop("acct_last_rotated_key", None)
            if isinstance(rotated, tuple) and len(rotated) == 2:
                st.info(t(ui_language, "accounts_rotated_ok", user=rotated[0]))
                st.code(rotated[1], language="text")

            active_count = sum(1 for r in existing if r.is_active)
            saved_auth_toggle = bool(config.ui.get("accounts_auth_enabled", False))
            require_login = st.checkbox(
                t(ui_language, "accounts_require_login"),
                value=saved_auth_toggle and active_count > 0,
                disabled=active_count == 0,
                key="acct_require_login_cb",
            )
            set_runtime_config("ui", "accounts_auth_enabled", bool(require_login))

            pqc_info = pqc_crypto.get_pqc_status()
            badge_key = "pqc_badge_ready" if pqc_info.get("ready") else "pqc_badge_partial"
            st.caption(
                t(ui_language, badge_key, openssl=pqc_info.get("openssl_version", "OpenSSL"))
            )

            if not existing:
                st.info(t(ui_language, "accounts_none"))
            else:
                for rec in existing[:30]:
                    rc1, rc2, rc3, rc4, rc5 = st.columns([2.2, 1.0, 1.6, 1.2, 1.0])
                    badge = "🟢" if rec.is_active else "⚪"
                    rc1.write(f"{badge} **{rec.username}** ({rec.role})")
                    rc2.code(f"{rec.api_key_prefix}…", language="text")
                    if rc3.button(
                        t(ui_language, "accounts_rotate_key"),
                        key=f"acct_rot_{rec.account_id}",
                        width="stretch",
                    ):
                        _, new_k = store.rotate_api_key(rec.account_id)
                        st.session_state["acct_last_rotated_key"] = (rec.username, new_k)
                        st.rerun()
                    toggle_label = (
                        t(ui_language, "accounts_disable")
                        if rec.is_active
                        else t(ui_language, "accounts_enable")
                    )
                    if rc4.button(
                        toggle_label,
                        key=f"acct_tog_{rec.account_id}",
                        width="stretch",
                    ):
                        store.set_active(rec.account_id, not rec.is_active)
                        st.rerun()
                    if rc5.button(
                        t(ui_language, "accounts_delete"),
                        key=f"acct_del_{rec.account_id}",
                        width="stretch",
                    ):
                        store.delete_account(rec.account_id)
                        st.rerun()


def _apply_preset_settings(
    settings: dict[str, Any], set_runtime_config, ui_language: str = "en"
) -> None:
    ui_keys = (
        "video_fit_mode",
        "video_transition_mode",
        "video_clip_duration",
        "video_clip_speed",
        "image_motion",
        "subtitle_enabled",
        "subtitle_display_mode",
        "subtitle_animation",
        "subtitle_position",
        "font_name",
        "font_size",
        "text_fore_color",
        "stroke_color",
        "stroke_width",
        "subtitle_highlight_color",
        "subtitle_max_words_per_line",
        "subtitle_uppercase",
        "audio_ducking_enabled",
        "audio_loudnorm_enabled",
        "bgm_fade_in_seconds",
        "progress_bar_enabled",
        "progress_bar_color",
        "hook_title_text",
        "generate_thumbnail",
        "export_seo_metadata",
        "script_preset",
        "target_duration_seconds",
    )
    for k in ui_keys:
        if k in settings:
            set_runtime_config("ui", k, settings[k])

    lang = ui_language or st.session_state.get("ui_language") or config.ui.get("language", "en")

    def _set_localized_select(base_key: str, val: Any) -> None:
        if val is None:
            return
        st.session_state[f"{base_key}_{lang}"] = val
        st.session_state[base_key] = val

    if "video_aspect" in settings:
        src = str(config.app.get("video_source", "pexels") or "pexels")
        set_runtime_config("ui", f"video_aspect_{src}", settings["video_aspect"])
        _set_localized_select(f"video_aspect_for_{src}", settings["video_aspect"])
    if "video_codec" in settings:
        set_runtime_config("app", "video_codec", settings["video_codec"])
        _set_localized_select("video_encoder_select", settings["video_codec"])

    # Sync stable_selectbox localized widget keys so controls reflect the applied preset immediately.
    localized_select_map = {
        "video_fit_mode_select": settings.get("video_fit_mode"),
        "video_transition_mode_select": settings.get("video_transition_mode"),
        "video_clip_duration_select": settings.get("video_clip_duration"),
        "image_motion_select": settings.get("image_motion"),
        "subtitle_display_mode_select": settings.get("subtitle_display_mode"),
        "subtitle_animation_select": settings.get("subtitle_animation"),
        "subtitle_position_select": settings.get("subtitle_position"),
        "font_name_select": settings.get("font_name"),
    }
    for base_key, val in localized_select_map.items():
        _set_localized_select(base_key, val)

    # Sync direct non-localized widget keys (checkboxes, sliders, color pickers, Pro Studio controls).
    direct_widget_map = {
        "video_clip_speed_slider": settings.get("video_clip_speed"),
        "subtitle_enabled_checkbox": settings.get("subtitle_enabled"),
        "font_size_slider": settings.get("font_size"),
        "font_color_picker": settings.get("text_fore_color"),
        "stroke_color_picker": settings.get("stroke_color"),
        "stroke_width_slider": settings.get("stroke_width"),
        "pro_script_preset_select": settings.get("script_preset"),
        "pro_target_duration_input": settings.get("target_duration_seconds"),
        "pro_karaoke_highlight_color": settings.get("subtitle_highlight_color"),
        "pro_karaoke_words_slider": settings.get("subtitle_max_words_per_line"),
        "pro_subtitle_uppercase_cb": settings.get("subtitle_uppercase"),
        "pro_audio_ducking_cb": settings.get("audio_ducking_enabled"),
        "pro_audio_loudnorm_cb": settings.get("audio_loudnorm_enabled"),
        "pro_bgm_fade_in_slider": settings.get("bgm_fade_in_seconds"),
        "pro_hook_title_input": settings.get("hook_title_text"),
        "pro_progress_bar_cb": settings.get("progress_bar_enabled"),
        "pro_progress_bar_color": settings.get("progress_bar_color"),
        "pro_gen_thumbnail_cb": settings.get("generate_thumbnail"),
        "pro_export_seo_cb": settings.get("export_seo_metadata"),
    }
    for widget_key, val in direct_widget_map.items():
        if val is not None:
            st.session_state[widget_key] = val


def _queue_preset_application(
    settings: dict[str, Any], label: str, ui_language: str
) -> None:
    st.session_state["mpt_pending_pro_preset"] = {
        "settings": dict(settings),
        "label": label,
        "ui_language": ui_language,
    }


def apply_pending_preset(ui_language: str, set_runtime_config) -> None:
    """Apply any queued preset BEFORE main studio widgets are instantiated."""
    pending = st.session_state.pop("mpt_pending_pro_preset", None)
    if not isinstance(pending, dict):
        return
    settings = pending.get("settings")
    if isinstance(settings, dict):
        _apply_preset_settings(
            settings,
            set_runtime_config,
            ui_language=pending.get("ui_language") or ui_language,
        )
        label = str(pending.get("label") or "")
        if label:
            st.toast(t(ui_language, "preset_applied", name=label))


def render_quickstart_strip(ui_language: str, set_runtime_config) -> None:
    """Render an immediately visible 4-button 1-click creator format bar above the studio grid."""
    apply_pending_preset(ui_language, set_runtime_config)
    pqc_ok = bool(pqc_crypto.get_pqc_status().get("ready"))
    hint_html = (
        f'<span class="mpt-quickstart-hint"><span class="mpt-quickstart-dot"></span>'
        f'{html.escape(t(ui_language, "quickstart_pqc_pill"))}</span>'
        if pqc_ok
        else ""
    )
    st.markdown(
        f'<div class="mpt-quickstart-label">'
        f'<span>{html.escape(t(ui_language, "quickstart_heading"))}</span>'
        f"{hint_html}"
        f"</div>",
        unsafe_allow_html=True,
    )
    quick_ids = ("tiktok_viral", "youtube_shorts", "youtube_explainer", "instagram_feed")
    cols = st.columns(4, gap="small")
    for col, pid in zip(cols, quick_ids):
        with col:
            with st.container(key=f"quick_preset_{pid}"):
                if st.button(
                    t(ui_language, f"quick_btn_{pid}"),
                    key=f"quick_preset_btn_{pid}",
                    width="stretch",
                ):
                    _queue_preset_application(
                        presets.BUILTIN_PRESETS[pid]["settings"],
                        presets.preset_label(pid, ui_language),
                        ui_language,
                    )
                    st.rerun()


def render_preset_bar(ui_language: str, set_runtime_config) -> None:
    """Render a compact 1-click Creator Preset & Local Profile selector bar."""
    user_profiles = presets.list_user_profiles()
    options = [""] + [f"builtin:{pid}" for pid in presets.BUILTIN_PRESETS] + [
        f"user:{name}" for name in sorted(user_profiles)
    ]

    def _fmt(opt: str) -> str:
        if not opt:
            return t(ui_language, "preset_none")
        if opt.startswith("builtin:"):
            return "★ " + presets.preset_label(opt.removeprefix("builtin:"), ui_language)
        return "👤 " + opt.removeprefix("user:")

    with st.expander(t(ui_language, "preset_bar_title"), expanded=False):
        c1, c2, c3, c4 = st.columns([3, 1, 2, 1])
        chosen = c1.selectbox(
            t(ui_language, "preset_select"),
            options=options,
            format_func=_fmt,
            key="pro_preset_selector",
            label_visibility="collapsed",
        )
        if c2.button(
            t(ui_language, "preset_apply"),
            key="pro_preset_apply_btn",
            disabled=not chosen,
            width="stretch",
        ):
            if chosen.startswith("builtin:"):
                pid = chosen.removeprefix("builtin:")
                _queue_preset_application(
                    presets.BUILTIN_PRESETS[pid]["settings"],
                    presets.preset_label(pid, ui_language),
                    ui_language,
                )
                st.rerun()
            elif chosen.startswith("user:"):
                pname = chosen.removeprefix("user:")
                if pname in user_profiles:
                    _queue_preset_application(
                        user_profiles[pname],
                        pname,
                        ui_language,
                    )
                    st.rerun()

        new_name = c3.text_input(
            t(ui_language, "profile_save_name"),
            placeholder=t(ui_language, "profile_save_name"),
            key="pro_profile_name_input",
            label_visibility="collapsed",
        )
        if c4.button(
            t(ui_language, "profile_save_btn"),
            key="pro_profile_save_btn",
            disabled=not (new_name or "").strip(),
            width="stretch",
        ):
            snapshot = {
                k: config.ui.get(k)
                for k in (
                    "video_fit_mode",
                    "video_transition_mode",
                    "video_clip_duration",
                    "video_clip_speed",
                    "image_motion",
                    "subtitle_enabled",
                    "subtitle_display_mode",
                    "subtitle_animation",
                    "subtitle_position",
                    "font_name",
                    "font_size",
                    "text_fore_color",
                    "stroke_color",
                    "stroke_width",
                    "subtitle_highlight_color",
                    "subtitle_max_words_per_line",
                    "subtitle_uppercase",
                    "audio_ducking_enabled",
                    "audio_loudnorm_enabled",
                    "bgm_fade_in_seconds",
                    "progress_bar_enabled",
                    "progress_bar_color",
                    "hook_title_text",
                    "generate_thumbnail",
                    "export_seo_metadata",
                    "script_preset",
                    "target_duration_seconds",
                )
                if k in config.ui
            }
            presets.save_user_profile(new_name.strip(), snapshot)
            st.toast(t(ui_language, "profile_saved", name=new_name.strip()))
            st.rerun()

        if chosen.startswith("user:"):
            pname = chosen.removeprefix("user:")
            if st.button(
                f"{t(ui_language, 'profile_delete_btn')}: {pname}",
                key="pro_profile_delete_btn",
            ):
                presets.delete_user_profile(pname)
                st.toast(t(ui_language, "profile_deleted", name=pname))
                st.rerun()


def render_pro_studio_controls(ui_language: str, params, set_runtime_config) -> None:
    """Render Pro Studio expander for narrative preset, karaoke styling, FFmpeg audio mastering, and overlays."""
    with st.expander(t(ui_language, "pro_studio_expander"), expanded=False):
        col_a, col_b, col_c = st.columns(3)

        with col_a:
            preset_keys = ["", "viral_hook", "explainer", "storytelling", "listicle", "news_flash"]
            saved_sp = str(config.ui.get("script_preset", "") or "")
            if saved_sp not in preset_keys:
                saved_sp = ""
            params.script_preset = st.selectbox(
                t(ui_language, "script_preset"),
                options=preset_keys,
                index=preset_keys.index(saved_sp),
                format_func=lambda v: t(ui_language, f"script_preset_{v or 'none'}"),
                key="pro_script_preset_select",
            )
            set_runtime_config("ui", "script_preset", params.script_preset)

            saved_dur = int(config.ui.get("target_duration_seconds", 0) or 0)
            chosen_dur = st.number_input(
                t(ui_language, "target_duration"),
                min_value=0,
                max_value=300,
                step=5,
                value=saved_dur,
                key="pro_target_duration_input",
            )
            params.target_duration_seconds = int(chosen_dur) if chosen_dur > 0 else None
            set_runtime_config("ui", "target_duration_seconds", int(chosen_dur))

            params.subtitle_highlight_color = st.color_picker(
                t(ui_language, "karaoke_highlight"),
                value=str(config.ui.get("subtitle_highlight_color", "#FFE600") or "#FFE600"),
                key="pro_karaoke_highlight_color",
            )
            set_runtime_config("ui", "subtitle_highlight_color", params.subtitle_highlight_color)

            params.subtitle_max_words_per_line = int(
                st.slider(
                    t(ui_language, "karaoke_words"),
                    min_value=1,
                    max_value=8,
                    value=int(config.ui.get("subtitle_max_words_per_line", 4) or 4),
                    key="pro_karaoke_words_slider",
                )
            )
            set_runtime_config("ui", "subtitle_max_words_per_line", params.subtitle_max_words_per_line)

            params.subtitle_uppercase = st.checkbox(
                t(ui_language, "subtitle_uppercase"),
                value=bool(config.ui.get("subtitle_uppercase", False)),
                key="pro_subtitle_uppercase_cb",
            )
            set_runtime_config("ui", "subtitle_uppercase", params.subtitle_uppercase)

        with col_b:
            params.audio_ducking_enabled = st.checkbox(
                t(ui_language, "audio_ducking"),
                value=bool(config.ui.get("audio_ducking_enabled", False)),
                key="pro_audio_ducking_cb",
            )
            set_runtime_config("ui", "audio_ducking_enabled", params.audio_ducking_enabled)

            params.audio_loudnorm_enabled = st.checkbox(
                t(ui_language, "audio_loudnorm"),
                value=bool(config.ui.get("audio_loudnorm_enabled", False)),
                key="pro_audio_loudnorm_cb",
            )
            set_runtime_config("ui", "audio_loudnorm_enabled", params.audio_loudnorm_enabled)

            params.bgm_fade_in_seconds = float(
                st.slider(
                    t(ui_language, "bgm_fade_in"),
                    min_value=0.0,
                    max_value=5.0,
                    step=0.1,
                    value=float(config.ui.get("bgm_fade_in_seconds", 0.0) or 0.0),
                    key="pro_bgm_fade_in_slider",
                )
            )
            set_runtime_config("ui", "bgm_fade_in_seconds", params.bgm_fade_in_seconds)

        with col_c:
            params.hook_title_text = st.text_input(
                t(ui_language, "hook_title"),
                value=str(config.ui.get("hook_title_text", "") or ""),
                key="pro_hook_title_input",
            )
            set_runtime_config("ui", "hook_title_text", params.hook_title_text)

            params.progress_bar_enabled = st.checkbox(
                t(ui_language, "progress_bar"),
                value=bool(config.ui.get("progress_bar_enabled", False)),
                key="pro_progress_bar_cb",
            )
            set_runtime_config("ui", "progress_bar_enabled", params.progress_bar_enabled)

            if params.progress_bar_enabled:
                params.progress_bar_color = st.color_picker(
                    t(ui_language, "progress_bar_color"),
                    value=str(config.ui.get("progress_bar_color", "#FF3B5C") or "#FF3B5C"),
                    key="pro_progress_bar_color",
                )
                set_runtime_config("ui", "progress_bar_color", params.progress_bar_color)

            params.generate_thumbnail = st.checkbox(
                t(ui_language, "gen_thumbnail"),
                value=bool(config.ui.get("generate_thumbnail", False)),
                key="pro_gen_thumbnail_cb",
            )
            set_runtime_config("ui", "generate_thumbnail", params.generate_thumbnail)

            params.export_seo_metadata = st.checkbox(
                t(ui_language, "export_seo"),
                value=bool(config.ui.get("export_seo_metadata", False)),
                key="pro_export_seo_cb",
            )
            set_runtime_config("ui", "export_seo_metadata", params.export_seo_metadata)


def render_live_subtitle_preview_panel(ui_language: str, params) -> None:
    """Render an interactive Pillow subtitle & safe-zone preview inside Col 4."""
    if not params.subtitle_enabled:
        return
    with st.expander(t(ui_language, "preview_title"), expanded=False):
        show_zones = st.checkbox(
            t(ui_language, "preview_safe_zones"),
            value=True,
            key="pro_preview_show_safe_zones",
        )
        default_sample = (
            "Boostez vos vidéos IA"
            if (ui_language or "").lower().startswith("fr")
            else "Boost your AI videos"
        )
        sample_text = st.text_input(
            t(ui_language, "preview_sample"),
            value=default_sample,
            key="pro_preview_sample_text",
        )
        aspect_val = getattr(params.video_aspect, "value", str(params.video_aspect or "9:16"))
        hi_color = str(
            st.session_state.get("pro_karaoke_highlight_color")
            or config.ui.get("subtitle_highlight_color")
            or getattr(params, "subtitle_highlight_color", "#FFE600")
            or "#FFE600"
        )
        is_upper = bool(
            st.session_state.get(
                "pro_subtitle_uppercase_cb",
                config.ui.get(
                    "subtitle_uppercase",
                    getattr(params, "subtitle_uppercase", False),
                ),
            )
        )
        pbar_enabled = bool(
            st.session_state.get(
                "pro_progress_bar_cb",
                config.ui.get(
                    "progress_bar_enabled",
                    getattr(params, "progress_bar_enabled", False),
                ),
            )
        )
        pbar_color = str(
            st.session_state.get("pro_progress_bar_color")
            or config.ui.get("progress_bar_color")
            or getattr(params, "progress_bar_color", "#FF3B5C")
            or "#FF3B5C"
        )
        hook_txt = str(
            st.session_state.get("pro_hook_title_input")
            if "pro_hook_title_input" in st.session_state
            else (
                config.ui.get("hook_title_text")
                or getattr(params, "hook_title_text", "")
                or ""
            )
        )
        png_bytes = preview.render_subtitle_preview_bytes(
            video_aspect=aspect_val,
            font_name=params.font_name or "BeVietnamPro-Bold.ttf",
            font_size=int(params.font_size or 60),
            text_fore_color=params.text_fore_color or "#FFFFFF",
            highlight_color=hi_color,
            stroke_color=params.stroke_color or "#000000",
            stroke_width=float(params.stroke_width or 1.5),
            background_color=params.text_background_color,
            rounded_background=bool(params.rounded_subtitle_background),
            subtitle_position=params.subtitle_position or "bottom",
            custom_position=float(params.custom_position or 70.0),
            display_mode=getattr(params, "subtitle_display_mode", "sentence"),
            uppercase=is_upper,
            show_safe_zones=show_zones,
            progress_bar_enabled=pbar_enabled,
            progress_bar_color=pbar_color,
            hook_title_text=hook_txt,
            sample_text=sample_text,
        )
        st.image(png_bytes, width="stretch")


def render_preflight_summary_bar(ui_language: str, params) -> None:
    """Display a sleek visual chip dock summarizing active pipeline configuration before Generate."""
    llm_provider = html.escape(str(config.app.get("llm_provider", "openai")))
    codec = html.escape(str(config.app.get("video_codec", "libx264") or "libx264"))
    aspect_val = html.escape(
        str(getattr(params.video_aspect, "value", str(params.video_aspect or "9:16")))
    )
    fit_val = html.escape(
        str(getattr(params.video_fit_mode, "value", params.video_fit_mode))
    )
    source_val = html.escape(str(params.video_source))
    audio_badges = []
    if getattr(params, "audio_ducking_enabled", False):
        audio_badges.append("Ducking")
    if getattr(params, "audio_loudnorm_enabled", False):
        audio_badges.append("-14 LUFS")
    audio_tag = html.escape(" + ".join(audio_badges) if audio_badges else "Standard")
    sub_tag = html.escape(
        f"{params.subtitle_display_mode} · {params.subtitle_position}"
        if params.subtitle_enabled
        else "Off"
    )
    pqc_chip = (
        '<span class="mpt-chip mpt-chip--green">'
        '<span class="mpt-quickstart-dot"></span>PQC FIPS 203/204</span>'
        if pqc_crypto.get_pqc_status().get("ready")
        else ""
    )
    st.markdown(
        f'<div class="mpt-preflight-dock">'
        f'<span class="mpt-preflight-title">{html.escape(t(ui_language, "preflight_title"))}</span>'
        f'<span class="mpt-chip mpt-chip--blue">LLM · {llm_provider}</span>'
        f'<span class="mpt-chip">Source · {source_val}</span>'
        f'<span class="mpt-chip mpt-chip--indigo">{aspect_val} · {fit_val}</span>'
        f'<span class="mpt-chip">Codec · {codec}</span>'
        f'<span class="mpt-chip mpt-chip--orange">Audio · {audio_tag}</span>'
        f'<span class="mpt-chip">Captions · {sub_tag}</span>'
        f"{pqc_chip}"
        f"</div>",
        unsafe_allow_html=True,
    )
