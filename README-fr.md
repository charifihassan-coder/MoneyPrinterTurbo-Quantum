<div align="center">

# MoneyPrinterTurbo Quantum

### Le Premier Studio Vidéo IA Open-Source Prêt pour l'Ère Post-Quantique

**Transformez un sujet ou un fichier CSV en vidéos courtes TikTok, Reels & YouTube Shorts de qualité studio — accéléré par FFmpeg natif & Apple Silicon GPU, sécurisé par les standards NIST FIPS 203 (`ML-KEM-768`) & FIPS 204 (`ML-DSA-65`).**

[![Post-Quantum](https://img.shields.io/badge/Post--Quantique-FIPS%20203%20%7C%20FIPS%20204-10B981?style=for-the-badge)](app/utils/pqc_crypto.py)
[![FFmpeg Native](https://img.shields.io/badge/FFmpeg-Karaoke%20%7C%20xfade%20%7C%20-14%20LUFS-22D3EE?style=for-the-badge)](app/services/ffmpeg_pipeline.py)
[![Français 100%](https://img.shields.io/badge/Fran%C3%A7ais-100%25%20(839%2F839)-F59E0B?style=for-the-badge)](webui/i18n/fr.json)
[![Tests](https://img.shields.io/badge/Tests-3%2C950%2B%20Pass%C3%A9s-8B5CF6?style=for-the-badge)](test/)
[![License](https://img.shields.io/badge/Licence-MIT-blue?style=for-the-badge)](LICENSE)

[English](README.md) · **Français** · [简体中文](README-zh.md) · [日本語](README-ja.md) · [Releases](https://github.com/charifihassan-coder/MoneyPrinterTurbo-Quantum/releases)

<br>

![MoneyPrinterTurbo Quantum — Démo 1080p](docs/media/promo-preview.gif)

*[Voir la vidéo de lancement 1080p 30 ips avec audio masterisé -14 LUFS](docs/media/promo-github-1080p.mp4) · [English 1080p Demo](docs/media/promo-en-1080p.mp4)*

</div>

---

## Pourquoi MoneyPrinterTurbo Quantum ?

Basé sur le projet open-source MIT [harry0703/MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) (`v1.3.11`), **MoneyPrinterTurbo Quantum** modernise et durcit l'ensemble de la chaîne : rendu vidéo/audio FFmpeg natif, accélération matérielle Apple Silicon, reprise sur checkpoints, multi-comptes auto, interface 100 % française et cryptographie post-quantique native.

| Capacité | Officiel `v1.3.11` | **MoneyPrinterTurbo Quantum** |
|---|---|---|
| **Sous-titres & Zones sûres** | Rendu MoviePy PNG basique | **Karaoke ASS natif FFmpeg** (mot actif surligné, pop-spring, zones sûres `tiktok_safe` / `reels_safe` / `shorts_safe`) |
| **Audio Mastering** | Volume fixe | **Auto-ducking `sidechaincompress` + normalisation EBU R128 `-14 LUFS` + limiteur + fondus BGM** |
| **Transitions & Formats** | Coupes simples, `9:16` / `16:9` / `1:1` | **Transitions `xfade`** (`CrossDissolve`, `SmoothLeft`, `WipeLeft`, `FlashWhite`), **Instagram `4:5`**, **`blur_pad`**, **Ken Burns** |
| **GPU Apple Silicon** | Bitrate cassé sur VideoToolbox | **Encodage matériel `h264_videotoolbox` / `hevc_videotoolbox`** (`-q:v 65 -allow_sw 1 +faststart`, BT.709) |
| **Sécurité Post-Quantique** | Crypto classique uniquement | **Coffre hybride `X25519 + ML-KEM-768 + AES-256-GCM` (FIPS 203), signatures `ML-DSA-65` (FIPS 204), clés `SHA3-512`, OpenSSL 3.5+ `X25519MLKEM768`** |
| **Sécurité Web & Docker** | `0.0.0.0`, Docker root, sans SSRF | **Écoute `127.0.0.1`, garde SSRF globale, rate-limiting par route, Docker non-root, `/healthz` PQC** |
| **Persistance & Reprise** | Mémoire vive (perdu au redémarrage) | **SQLite WAL par défaut** + **checkpoints atomiques par étape** (`--resume` & `POST /api/v1/tasks/{id}/retry`) |
| **Multi-Comptes Auto** | Utilisateur unique | **Comptes locaux SQLite + création auto en lot** (`scrypt` 512-bit, clés 384-bit `mpt_…`, rôles, export Coffre PQC) |
| **CLI Batch & Automatisation** | JSON séquentiel | **Batch parallèle `--workers` CSV / YAML / JSON**, chaînes de secours LLM/stock, `cover-1.jpg` + pack SEO `metadata.json`, webhooks signés |
| **WebUI & Français** | FR partiel (~60 %), sans aperçu | **Pro Studio**, 4 modèles créateur en 1 clic, **aperçu Pillow temps réel**, **parité FR 100 % (839/839 clés)**, catalogue de 29 BGM nommées |

---

## Démarrage en 30 secondes

```bash
git clone https://github.com/charifihassan-coder/MoneyPrinterTurbo-Quantum.git
cd MoneyPrinterTurbo-Quantum
uv sync

# 1. Lancer l'interface WebUI Pro Studio (en français)
uv run streamlit run ./webui/Main.py --server.address=127.0.0.1

# 2. Ou lancer l'API FastAPI durcie (+ /healthz)
uv run python main.py
```

### Commandes CLI phares (Batch, Multi-Comptes Auto & Post-Quantique)

```bash
# Vérifier la posture Post-Quantique (OpenSSL 3.5+, ML-KEM-768, ML-DSA-65)
uv run python cli.py --pqc-status

# Créer 5 comptes locaux automatiquement et chiffrer les identifiants en ML-KEM-768 + X25519 + AES-256-GCM
uv run python cli.py \
  --auto-create-accounts 5 \
  --account-prefix studio \
  --account-role creator \
  --account-email-domain studio.local \
  --accounts-export ./coffre-studio.pqc.json \
  --accounts-export-pqc

# Déchiffrer le coffre PQC localement
uv run python cli.py --pqc-decrypt ./coffre-studio.pqc.json

# Générer un lot parallèle de vidéos virales depuis un fichier CSV
uv run python cli.py \
  --batch-file campagnes.csv \
  --workers 4 \
  --script-preset viral_hook \
  --subtitle-display-mode karaoke \
  --subtitle-position tiktok_safe \
  --audio-ducking \
  --audio-loudnorm \
  --generate-thumbnail \
  --export-seo-metadata

# Signer et vérifier un artefact en FIPS 204 ML-DSA-65
uv run python cli.py --pqc-sign ./metadata.json
uv run python cli.py --pqc-verify ./metadata.json --pqc-sig "<SIGNATURE>"
```

---

## Crédits & Licence

- Développé sur la base du projet open-source [harry0703/MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) sous **licence MIT** ([LICENSE](LICENSE)).
- Si ce dépôt vous est utile, pensez à laisser une **Star** sur GitHub !
