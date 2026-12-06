<div align="center">

# MoneyPrinterTurbo Quantum

### The First Post-Quantum AI Short-Video Studio (Open Source)

**Turn a single prompt or CSV into broadcast-mastered TikTok, Reels & YouTube Shorts — accelerated by native FFmpeg & Apple Silicon GPU, hardened with NIST FIPS 203 (`ML-KEM-768`) & FIPS 204 (`ML-DSA-65`) cryptography.**

[![Post-Quantum](https://img.shields.io/badge/Post--Quantum-FIPS%20203%20%7C%20FIPS%20204-10B981?style=for-the-badge)](app/utils/pqc_crypto.py)
[![FFmpeg Native](https://img.shields.io/badge/FFmpeg-ASS%20Karaoke%20%7C%20xfade%20%7C%20-14%20LUFS-22D3EE?style=for-the-badge)](app/services/ffmpeg_pipeline.py)
[![Apple Silicon](https://img.shields.io/badge/Apple%20Silicon-VideoToolbox%20GPU-8B5CF6?style=for-the-badge)](app/services/ffmpeg_pipeline.py)
[![Tests](https://img.shields.io/badge/Tests-3%2C950%2B%20Passing-F59E0B?style=for-the-badge)](test/)
[![License](https://img.shields.io/badge/License-MIT-blue?style=for-the-badge)](LICENSE)

**English** · [Français](README-fr.md) · [简体中文](README-zh.md) · [日本語](README-ja.md) · [Releases](https://github.com/charifihassan-coder/MoneyPrinterTurbo-Quantum/releases)

<br>

![MoneyPrinterTurbo Quantum — 1080p Launch Demo](docs/media/promo-en-preview.gif)

*[Watch the full 1080p 30fps launch video with -14 LUFS soundtrack](docs/media/promo-en-1080p.mp4) · [Version française 1080p](docs/media/promo-github-1080p.mp4)*

</div>

---

## Why MoneyPrinterTurbo Quantum?

Built on top of the MIT-licensed [harry0703/MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) (`v1.3.11`), **MoneyPrinterTurbo Quantum** completely upgrades every layer — video rendering, audio mastering, AI pipeline reliability, multi-user workspaces, French i18n, and production-grade post-quantum security.

| Capability | Upstream `v1.3.11` | **MoneyPrinterTurbo Quantum** |
|---|---|---|
| **Subtitles & Safe Zones** | MoviePy PNG render, basic positions | **Native FFmpeg ASS Karaoke** (active-word highlight, pop-spring, `tiktok_safe` / `reels_safe` / `shorts_safe`) |
| **Audio Mastering** | Fixed volume mix | **FFmpeg `sidechaincompress` auto-ducking + EBU R128 `-14 LUFS` + peak limiter + smooth fades** |
| **Transitions & Formats** | Basic cuts, `9:16` / `16:9` / `1:1` | **FFmpeg `xfade`** (`CrossDissolve`, `SmoothLeft`, `WipeLeft`, `FlashWhite`), **`4:5` Instagram**, **`blur_pad`**, **Ken Burns** |
| **Apple Silicon GPU** | Broken bitrate flags on VideoToolbox | **Native `h264_videotoolbox` & `hevc_videotoolbox`** (`-q:v 65 -allow_sw 1 +faststart`, BT.709, `< 1s` renders) |
| **Post-Quantum Security** | Classical crypto only | **Hybrid `X25519 + ML-KEM-768 + AES-256-GCM` Vault (FIPS 203), `ML-DSA-65` signatures (FIPS 204), `SHA3-512` keys, OpenSSL 3.5+ `X25519MLKEM768`** |
| **Web & Container Security** | `0.0.0.0`, root Docker, no SSRF guard | **`127.0.0.1` default, global SSRF guard, per-route rate limiting, non-root Docker, `/healthz` PQC probe** |
| **Persistence & Recovery** | In-memory (lost on restart) or Redis | **Zero-config SQLite WAL** + **atomic stage checkpoints** (`--resume` & `POST /api/v1/tasks/{id}/retry`) |
| **Multi-User & Auto Accounts** | Single shared user | **SQLite local accounts + 1-click batch auto-provisioning** (`scrypt` 512-bit, 384-bit `mpt_…` keys, RBAC, PQC Vault export) |
| **Batch & Automation** | Sequential JSON CLI | **Parallel `--workers` CSV / YAML / JSON CLI**, LLM/stock fallback chains, `cover-1.jpg` + `metadata.json` SEO bundle, signed webhooks |
| **WebUI & French i18n** | Partial FR (~60%), no live preview | **Pro Studio UI**, 4 1-click creator presets, **live Pillow caption + safe-zone preview**, **100% FR parity (839/839 keys)**, 29-track named BGM catalog |

---

## 30-Second Quickstart

### Prerequisites
- Python **3.11+** & [`uv`](https://docs.astral.sh/uv/) (recommended) — FFmpeg is bundled automatically via `imageio-ffmpeg`
- Works on **macOS (Apple Silicon GPU accelerated)**, **Linux**, and **Windows**

### 1. Clone & Launch Pro Studio WebUI

```bash
git clone https://github.com/charifihassan-coder/MoneyPrinterTurbo-Quantum.git
cd MoneyPrinterTurbo-Quantum
uv sync

# Start the Pro Studio WebUI on localhost
uv run streamlit run ./webui/Main.py --server.address=127.0.0.1
```

Open **`http://127.0.0.1:8501`** — pick one of the **4 built-in Creator Presets** (TikTok Viral, YouTube Shorts, YouTube Explainer 16:9, Instagram Feed 4:5), preview your karaoke captions & safe zones in real time, and render!

### 2. Launch the Hardened FastAPI Server

```bash
uv run python main.py
# Health + live Post-Quantum posture check:
curl http://127.0.0.1:8080/healthz
```

### 3. Parallel CLI Batch Rendering (CSV / YAML / JSON)

```bash
uv run python cli.py \
  --batch-file campaigns.csv \
  --workers 4 \
  --script-preset viral_hook \
  --subtitle-display-mode karaoke \
  --subtitle-position tiktok_safe \
  --audio-ducking \
  --audio-loudnorm \
  --progress-bar \
  --generate-thumbnail \
  --export-seo-metadata \
  --resume-batch run.jsonl
```

---

## Post-Quantum Security Architecture (FIPS 203 & FIPS 204)

MoneyPrinterTurbo Quantum ships real, verifiable NIST-standardized post-quantum cryptography powered by `OpenSSL 3.5+` and `cryptography 50+` — zero custom toy math, zero external C compilation required.

```mermaid
flowchart LR
    A[Sensitive Export / Config] --> B["Hybrid KEM: X25519 + ML-KEM-768 (FIPS 203)"]
    B --> C["HKDF-SHA512 Combiner (SP 800-227)"]
    C --> D["AES-256-GCM + AAD Vault (.pqc.json)"]
    E[Webhooks & Video Manifests] --> F["ML-DSA-65 Signature (FIPS 204) + HMAC-SHA512"]
    F --> G["Public Key Verification via /api/v1/accounts/pqc/public-keys"]
    H[Outbound API & Stock Traffic] --> I["SSRF Guard + TLS 1.3 X25519MLKEM768"]
```

### Verify Your Live PQC Posture & Use the PQC CLI

```bash
# 1. Inspect runtime PQC readiness (OpenSSL, ML-KEM-768, ML-DSA-65, SHA3-512)
uv run python cli.py --pqc-status

# 2. Auto-provision 5 local accounts and export credentials inside a Hybrid ML-KEM-768 Vault
uv run python cli.py \
  --auto-create-accounts 5 \
  --account-prefix studio \
  --account-role creator \
  --account-email-domain studio.local \
  --accounts-export ./studio-vault.pqc.json \
  --accounts-export-pqc

# 3. Decrypt the PQC Vault locally
uv run python cli.py --pqc-decrypt ./studio-vault.pqc.json

# 4. Sign & verify any artifact (e.g. metadata.json or release manifest) with ML-DSA-65
uv run python cli.py --pqc-sign ./metadata.json
uv run python cli.py --pqc-verify ./metadata.json --pqc-sig "<BASE64_SIGNATURE>"
```

### Key Security Controls
- **Hybrid At-Rest Encryption**: `X25519 + ML-KEM-768 + HKDF-SHA512 + AES-256-GCM` with authenticated envelope metadata (`app/utils/pqc_crypto.py`).
- **Dual-Signed Webhooks**: Every webhook attaches `X-MPT-Signature` (legacy `HMAC-SHA256`), `X-MPT-Signature-SHA512` (CNSA 2.0), and `X-MPT-Signature-MLDSA65` (FIPS 204 verifiable via `GET /api/v1/accounts/pqc/public-keys`).
- **Local Multi-User Accounts**: SQLite WAL store (`storage/accounts.db`, `chmod 0600`), 512-bit `scrypt` passwords, 384-bit `mpt_...` API keys hashed with `SHA3-512`, isolated workspaces, RBAC (`admin` / `creator` / `viewer`), and optional WebUI login gate (`MPT_ACCOUNTS_AUTH=true`).
- **Global SSRF & Hardening**: Unconditional cloud metadata blocking (`169.254.169.254`, `metadata.google.internal`), redirect header stripping, token-bucket rate limiting, `127.0.0.1` safe bind default, non-root `USER mpt` Dockerfiles (`Dockerfile` on Debian Trixie, `Dockerfile.gpu` on CUDA 12.6 / Ubuntu 24.04).

---

## Core Feature Highlights

<details>
<summary><b>1. Native FFmpeg Video, Audio & Karaoke Engine</b></summary>

- **Native ASS Karaoke** (`app/services/ass_subtitles.py`): grouped active-word highlights (2–5 words), pop-spring animation, uppercase option, and social platform safe zones (`tiktok_safe`, `reels_safe`, `shorts_safe`).
- **Broadcast Audio Mastering** (`app/services/ffmpeg_pipeline.py`): FFmpeg `sidechaincompress` ducking under narration, EBU R128 `-14 LUFS` loudness normalization + `alimiter`, BGM fade-in/out.
- **Visual Polish**: `xfade` transitions (`CrossDissolve`, `SmoothLeft`, `SmoothRight`, `WipeLeft`, `FlashWhite`), `blur_pad` background fill, Ken Burns camera trajectories (`zoom_out`, `pan_left`, `pan_right`, `ken_burns`), Instagram `4:5` (`1080×1350`), opening Hook Title banner, retention progress bar, PNG watermark, and automatic `cover-1.jpg` thumbnail extraction.

</details>

<details>
<summary><b>2. AI Pipeline, Checkpoints & Cross-Posting Automation</b></summary>

- **5 Narrative Script Presets**: `viral_hook`, `explainer`, `storytelling`, `listicle`, `news_flash` with target duration word budgeting and `[pause: ...]` tag preservation.
- **Fault Tolerance**: atomic per-stage checkpoints (`checkpoints.json`), `--resume` / `--start-from` CLI flags, `POST /api/v1/tasks/{task_id}/retry`, LLM provider fallback chains (`llm_fallback_providers`), and stock provider fallback chains (`material_fallback_sources`).
- **SEO & Distribution**: `metadata.json` export per platform, Upload-Post scheduling (`scheduled_publish_at`), `POST /api/v1/tasks/{task_id}/cross-post`, and Discord / Slack / generic signed webhooks.

</details>

<details>
<summary><b>3. Pro Studio WebUI, French 100% i18n & Desktop Tauri</b></summary>

- **1-Click Creator Presets & Local Profiles**: switch between TikTok Viral, YouTube Shorts, YouTube 16:9 Explainer, and Instagram 4:5 or save unlimited named profiles.
- **Live Pillow Preview**: inspect typography, karaoke highlight color, hook banner, progress bar, and TikTok/Reels/Shorts safe-zone overlays before rendering.
- **100% French Localization**: full `839/839` key parity with English (including all LLM/TTS provider guides), curated FR/EN catalog for all 29 built-in BGM tracks, Azure voice language filter, searchable task history, and localized Tauri Desktop app (`main.rs` Linux `xdg-open` fix + FR/EN/ZH dialogs).

</details>

---

## REST API Quick Reference

| Endpoint | Description |
|---|---|
| `GET /healthz` | Readiness check (FFmpeg, storage, SQLite/Redis state, live **PQC posture**) |
| `POST /api/v1/videos` | Enqueue a video generation task (supports all Karaoke, xfade, audio mastering & overlay fields) |
| `POST /api/v1/tasks/{task_id}/retry` | Resume/retry an existing task from a verified checkpoint stage |
| `POST /api/v1/tasks/{task_id}/cross-post` | Trigger or schedule Upload-Post publishing for a completed task |
| `POST /api/v1/accounts/auto` | Auto-provision 1–50 local accounts with generated credentials & `mpt_…` API keys |
| `GET /api/v1/accounts/pqc/public-keys` | Fetch `ML-DSA-65` & `ML-KEM-768` public verification keys |

---

## Docker Deployment

```bash
# Hardened non-root CPU container (Debian Trixie + OpenSSL 3.5+)
docker compose up -d --build

# Or GPU container (CUDA 12.6 + Ubuntu 24.04)
docker build -f Dockerfile.gpu -t moneyprinterturbo-quantum:gpu .
```

---

## Verification & Quality

```bash
# Lint & bytecode check (0 errors)
uv run ruff check app cli.py main.py webui test scripts

# Run security, video/audio, checkpoints, WebUI, multi-accounts & Post-Quantum test suites
uv run python -X utf8 -m pytest -q \
  test/services/test_phase1_security_and_state.py \
  test/services/test_phase2_video_audio_subtitles.py \
  test/services/test_phase3_ai_checkpoints_cli.py \
  test/services/test_phase4_webui_i18n_desktop.py \
  test/services/test_accounts.py \
  test/services/test_pqc_crypto.py
```

---

## Credits & License

- Built with gratitude upon [harry0703/MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) under the **MIT License** ([LICENSE](LICENSE)).
- If this project helps you ship faster or stronger AI video pipelines, consider leaving a **Star** on GitHub!
