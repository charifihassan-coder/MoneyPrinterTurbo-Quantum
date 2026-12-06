"""Post-Quantum Cryptography (FIPS 203 ML-KEM-768, FIPS 204 ML-DSA-65, CNSA 2.0) tests."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

import cli
from app import asgi
from app.config import config
from app.services import accounts as account_service
from app.services import notifications
from app.services import state as sm
from app.services import version_checker
from app.utils import pqc_crypto

ROOT_DIR = Path(__file__).resolve().parents[2]
WEBUI_MAIN = ROOT_DIR / "webui" / "Main.py"


@pytest.fixture
def isolated_pqc_keystore(tmp_path):
    ks = pqc_crypto.PQCKeystore(keys_dir=str(tmp_path / "pqc_keys"))
    pqc_crypto.set_pqc_keystore(ks)
    try:
        yield ks
    finally:
        pqc_crypto.set_pqc_keystore(None)


@pytest.fixture
def isolated_account_store(tmp_path):
    store = account_service.AccountStore(
        db_path=str(tmp_path / "accounts.db"),
        workspaces_root=str(tmp_path / "workspaces"),
    )
    account_service.set_account_store(store)
    try:
        yield store
    finally:
        account_service.set_account_store(None)
        store.close()


def test_pqc_runtime_status_reports_fips_203_and_204_ready():
    pqc_crypto.get_pqc_status.cache_clear()
    status = pqc_crypto.get_pqc_status()
    assert status["ready"] is True
    assert status["tls13_supported"] is True
    assert status["tls_hybrid_mlkem_ready"] is True
    assert status["algorithms"]["ml_kem_768"] is True
    assert status["algorithms"]["ml_dsa_65"] is True
    assert status["algorithms"]["sha3_512"] is True
    assert "FIPS-203" in status["standards"]
    assert "FIPS-204" in status["standards"]


def test_hybrid_mlkem768_x25519_aes256gcm_seal_open_and_tamper_detection(
    isolated_pqc_keystore,
):
    ks = isolated_pqc_keystore
    secret_payload = b'{"api_key":"sk-super-secret","password":"P@ssw0rd!Quantum"}'
    env = ks.seal_bytes(secret_payload, context="unit-test")

    assert env["alg"] == pqc_crypto.HYBRID_VAULT_ALG
    assert env["version"] == 1
    assert "sk-super-secret" not in json.dumps(env)

    # Roundtrip succeeds and keys persist on disk with 0600 permissions.
    assert ks.open_bytes(env) == secret_payload
    if os.name != "nt":
        priv_path = os.path.join(ks.keys_dir, "vault_mlkem768.key.pem")
        assert (os.stat(priv_path).st_mode & 0o777) == 0o600

    # Reload from disk into a fresh keystore instance and decrypt again.
    reloaded = pqc_crypto.PQCKeystore(keys_dir=ks.keys_dir)
    assert reloaded.open_bytes(env) == secret_payload

    # Tampering with ciphertext, context (AAD), or ML-KEM ciphertext must fail authentication.
    tampered_ct = dict(env)
    raw_ct = bytearray(base64.urlsafe_b64decode(env["ciphertext"].encode("ascii")))
    raw_ct[0] ^= 0xFF
    tampered_ct["ciphertext"] = base64.urlsafe_b64encode(bytes(raw_ct)).decode("ascii")
    with pytest.raises(InvalidTag):
        ks.open_bytes(tampered_ct)

    tampered_ctx = dict(env, context="wrong-context")
    with pytest.raises(InvalidTag):
        ks.open_bytes(tampered_ctx)

    tampered_kem = dict(env)
    raw_kem = bytearray(base64.urlsafe_b64decode(env["mlkem_ct"].encode("ascii")))
    raw_kem[10] ^= 0x01
    tampered_kem["mlkem_ct"] = base64.urlsafe_b64encode(bytes(raw_kem)).decode("ascii")
    with pytest.raises(InvalidTag):
        ks.open_bytes(tampered_kem)


def test_mldsa65_sign_verify_and_public_key_export(isolated_pqc_keystore):
    ks = isolated_pqc_keystore
    msg = b'{"event":"task.completed","task_id":"t-42"}'
    sig_b64, key_id = ks.sign_mldsa65(msg)
    assert len(key_id) == 16

    bundle = ks.get_public_bundle()
    assert bundle["signing"]["algorithm"] == "ML-DSA-65"
    assert bundle["signing"]["key_id"] == key_id
    pub_pem = bundle["signing"]["public_key_pem"]

    # Verify with external public PEM only (simulating webhook receiver).
    assert ks.verify_mldsa65(msg, sig_b64, public_key_pem=pub_pem) is True
    assert ks.verify_mldsa65(msg + b"!", sig_b64, public_key_pem=pub_pem) is False
    assert ks.verify_mldsa65(msg, "invalid-sig", public_key_pem=pub_pem) is False


def test_accounts_use_sha3_512_and_accept_legacy_sha256_keys(
    isolated_account_store, tmp_path
):
    store = isolated_account_store
    rec, creds = store.create_account("quantum-user")
    assert len(creds["api_key"]) >= 64  # 384-bit urlsafe token + mpt_ prefix

    conn = sqlite3.connect(str(tmp_path / "accounts.db"))
    stored_hash, pw_hash = conn.execute(
        "SELECT api_key_hash, password_hash FROM accounts WHERE account_id = ?",
        (rec.account_id,),
    ).fetchone()
    assert stored_hash.startswith("sha3-512:")
    assert len(stored_hash.split(":", 1)[1]) == 128  # 512 bits hex
    assert len(pw_hash.split("$")[2]) == 128  # 64-byte scrypt output

    # Simulate a legacy pre-PQC SHA-256 stored key hash and verify seamless compatibility.
    legacy_key = "mpt_" + ("A" * 40)
    legacy_hash = hashlib.sha256(legacy_key.encode("utf-8")).hexdigest()
    conn.execute(
        "UPDATE accounts SET api_key_hash = ? WHERE account_id = ?",
        (legacy_hash, rec.account_id),
    )
    conn.commit()
    conn.close()

    verified = store.verify_api_key(legacy_key)
    assert verified is not None and verified.account_id == rec.account_id


def test_webhooks_attach_hmac_sha512_and_verifiable_mldsa65_signature(
    isolated_pqc_keystore,
):
    captured = {}

    def fake_post(url, data=None, headers=None, **kwargs):
        captured["url"] = url
        captured["data"] = data
        captured["headers"] = dict(headers or {})
        return SimpleNamespace(status_code=200)

    with (
        patch.object(
            notifications.url_security,
            "validate_outbound_url",
            side_effect=lambda u: u,
        ),
        patch.object(notifications.requests, "post", side_effect=fake_post),
    ):
        ok = notifications.dispatch_task_webhook(
            "task.completed",
            "task-pqc-1",
            {"videos": ["final-1.mp4"]},
            webhook_url="https://hooks.example.com/mpt",
            webhook_secret="my-shared-secret",
        )
    assert ok is True
    headers = captured["headers"]
    assert headers["X-MPT-Signature"].startswith("sha256=")
    assert headers["X-MPT-Signature-SHA512"].startswith("sha512=")
    assert headers["X-MPT-Signature-MLDSA65"].startswith("mldsa65=")
    assert len(headers["X-MPT-PQC-Key-Id"]) == 16

    sig_b64 = headers["X-MPT-Signature-MLDSA65"].removeprefix("mldsa65=")
    pub_pem = isolated_pqc_keystore.get_public_bundle()["signing"]["public_key_pem"]
    assert (
        isolated_pqc_keystore.verify_mldsa65(
            captured["data"], sig_b64, public_key_pem=pub_pem
        )
        is True
    )


def test_healthz_and_pqc_public_keys_api_endpoints(isolated_pqc_keystore):
    with (
        patch.dict(config.app, {"api_key": "", "rate_limit_enabled": False}),
        patch.object(sm, "state", sm.MemoryState()),
        TestClient(asgi.app) as client,
    ):
        hz = client.get("/healthz")
        assert hz.status_code == 200
        hz_json = hz.json()
        assert hz_json["pqc"]["ready"] is True
        assert hz_json["pqc"]["algorithms"]["ml_kem_768"] is True

        pk = client.get("/api/v1/accounts/pqc/public-keys")
        assert pk.status_code == 200
        pk_data = pk.json()["data"]
        assert pk_data["status"]["ready"] is True
        assert "BEGIN PUBLIC KEY" in pk_data["keys"]["signing"]["public_key_pem"]
        assert "BEGIN PUBLIC KEY" in pk_data["keys"]["vault"]["mlkem768_public_key_pem"]


def test_cli_pqc_status_encrypted_export_decrypt_and_sign_verify(
    isolated_pqc_keystore, isolated_account_store, tmp_path, capsys
):
    assert cli.run_cli(["--pqc-status"]) == 0
    status_out = json.loads(capsys.readouterr().out)
    assert status_out["status"]["ready"] is True
    assert len(status_out["key_ids"]["signing"]) == 16

    # Auto-create 2 accounts with Hybrid PQC encrypted export!
    vault_file = tmp_path / "vault.pqc.json"
    assert (
        cli.run_cli(
            [
                "--auto-create-accounts",
                "2",
                "--account-prefix",
                "pqc",
                "--accounts-export",
                str(vault_file),
                "--accounts-export-pqc",
            ]
        )
        == 0
    )
    created_out = json.loads(capsys.readouterr().out)
    assert created_out["pqc_encrypted"] is True
    raw_vault_text = vault_file.read_text(encoding="utf-8")
    assert "pqc-01" not in raw_vault_text
    assert pqc_crypto.HYBRID_VAULT_ALG in raw_vault_text

    # Decrypt via CLI and verify original accounts JSON comes back intact!
    assert cli.run_cli(["--pqc-decrypt", str(vault_file)]) == 0
    decrypted_accounts = json.loads(capsys.readouterr().out)
    assert [a["username"] for a in decrypted_accounts] == ["pqc-01", "pqc-02"]

    # Sign and verify an artifact file with ML-DSA-65!
    sample_doc = tmp_path / "metadata.json"
    sample_doc.write_text('{"title":"Quantum Safe Video"}', encoding="utf-8")
    assert cli.run_cli(["--pqc-sign", str(sample_doc)]) == 0
    sig_payload = json.loads(capsys.readouterr().out)
    assert sig_payload["algorithm"] == "ML-DSA-65"

    assert (
        cli.run_cli(
            ["--pqc-verify", str(sample_doc), "--pqc-sig", sig_payload["signature"]]
        )
        == 0
    )
    verify_ok = json.loads(capsys.readouterr().out)
    assert verify_ok["valid"] is True

    # Tampered file fails ML-DSA-65 verification with exit code 1.
    sample_doc.write_text('{"title":"Tampered Video"}', encoding="utf-8")
    assert (
        cli.run_cli(
            ["--pqc-verify", str(sample_doc), "--pqc-sig", sig_payload["signature"]]
        )
        == 1
    )
    verify_bad = json.loads(capsys.readouterr().out)
    assert verify_bad["valid"] is False


def test_webui_shows_pqc_badge_and_encrypted_vault_download(
    isolated_pqc_keystore, isolated_account_store, tmp_path
):
    test_app = dict(config.app, video_source="pexels", llm_provider="openai")
    test_ui = dict(
        config.ui,
        language="fr",
        voice_mode="none",
        access_password="",
        accounts_auth_enabled=False,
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
        assert any("Post-Quantique actif" in str(c.value) for c in app.caption)

        btn = next(b for b in app.button if b.key == "acct_auto_create_btn")
        btn.click().run()
        assert not app.exception
        # Confirm the encrypted PQC vault download button rendered cleanly!
        assert any(
            getattr(w, "key", "") == "acct_dl_pqc_btn"
            or "ML-KEM-768" in str(getattr(w, "label", ""))
            for w in app.get("download_button")
        )
