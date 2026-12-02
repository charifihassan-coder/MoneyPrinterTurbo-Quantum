"""Tests for local MoneyPrinterTurbo multi-user accounts & auto-provisioning (SQLite, API, CLI, WebUI)."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

import cli
from app import asgi
from app.config import config
from app.services import accounts as account_service
from app.services import state as sm
from app.services import version_checker

ROOT_DIR = Path(__file__).resolve().parents[2]
WEBUI_MAIN = ROOT_DIR / "webui" / "Main.py"


def _widget_by_key(elements, key):
    return next(
        item
        for item in elements
        if str(getattr(item, "key", "")) == key
        or str(getattr(item, "key", "")).startswith(f"{key}_")
    )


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


def test_account_store_auto_create_auth_rotation_and_no_plaintext_storage(
    isolated_account_store, tmp_path
):
    store = isolated_account_store

    batch1 = store.auto_create_accounts(
        count=3, prefix="Studio", role="creator", email_domain="studio.local"
    )
    assert len(batch1) == 3
    assert [a["username"] for a in batch1] == ["studio-01", "studio-02", "studio-03"]
    assert all(a["email"].endswith("@studio.local") for a in batch1)
    assert all(a["api_key"].startswith("mpt_") for a in batch1)
    assert all(len(a["password"]) == 16 for a in batch1)
    assert all(os.path.isdir(a["workspace_dir"]) for a in batch1)

    # Second auto-create run skips existing usernames without collisions.
    batch2 = store.auto_create_accounts(count=2, prefix="studio", role="admin")
    assert [a["username"] for a in batch2] == ["studio-04", "studio-05"]
    assert all(a["role"] == "admin" for a in batch2)

    # Verify DB never stores plaintext password or plaintext API key.
    conn = sqlite3.connect(str(tmp_path / "accounts.db"))
    rows = conn.execute("SELECT password_hash, api_key_hash FROM accounts").fetchall()
    conn.close()
    raw_dump = " ".join(f"{r[0]} {r[1]}" for r in rows)
    for item in batch1 + batch2:
        assert item["password"] not in raw_dump
        assert item["api_key"] not in raw_dump

    first = batch1[0]
    # Authenticate by username and by email.
    authed = store.authenticate(first["username"], first["password"])
    assert authed is not None and authed.account_id == first["account_id"]
    assert authed.last_login_at is not None
    assert store.authenticate(first["email"], first["password"]) is not None
    assert store.authenticate(first["username"], "wrong-password") is None

    # API key auth and rotation.
    verified = store.verify_api_key(first["api_key"])
    assert verified is not None and verified.username == "studio-01"

    _, new_key = store.rotate_api_key(first["account_id"])
    assert new_key != first["api_key"]
    assert store.verify_api_key(first["api_key"]) is None
    assert store.verify_api_key(new_key) is not None

    # Reset password & disable/delete.
    _, new_pw = store.reset_password(first["username"])
    assert store.authenticate(first["username"], first["password"]) is None
    assert store.authenticate(first["username"], new_pw) is not None

    store.set_active(first["account_id"], False)
    assert store.authenticate(first["username"], new_pw) is None
    assert store.verify_api_key(new_key) is None

    assert store.delete_account(first["account_id"]) is True
    assert store.get_account(first["account_id"]) is None


def test_accounts_api_auto_provision_and_role_based_auth(isolated_account_store):
    asgi.reset_rate_limiter()
    with (
        patch.dict(config.app, {"api_key": "master-secret-key", "rate_limit_enabled": False}),
        patch.object(sm, "state", sm.MemoryState()),
        TestClient(asgi.app) as client,
    ):
        # Unauthenticated request rejected.
        assert client.get("/api/v1/accounts").status_code == 401

        # Master key auto-creates 2 creator accounts + 1 admin account.
        resp = client.post(
            "/api/v1/accounts/auto",
            headers={"x-api-key": "master-secret-key"},
            json={"count": 2, "prefix": "video", "role": "creator", "email_domain": "local.test"},
        )
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["created_count"] == 2
        creator_acct = data["accounts"][0]
        creator_key = creator_acct["api_key"]

        # Creator dedicated API key can inspect /accounts/me and list tasks...
        me_resp = client.get("/api/v1/accounts/me", headers={"x-api-key": creator_key})
        assert me_resp.status_code == 200
        assert me_resp.json()["data"]["account"]["username"] == "video-01"

        tasks_resp = client.get("/api/v1/tasks", headers={"x-api-key": creator_key})
        assert tasks_resp.status_code == 200

        # ...but creator key cannot perform admin account provisioning (403).
        forbidden = client.post(
            "/api/v1/accounts/auto",
            headers={"x-api-key": creator_key},
            json={"count": 1, "prefix": "hack"},
        )
        assert forbidden.status_code == 403

        # Login endpoint works with generated username + password.
        login_ok = client.post(
            "/api/v1/accounts/login",
            headers={"x-api-key": creator_key},
            json={"username": creator_acct["username"], "password": creator_acct["password"]},
        )
        assert login_ok.status_code == 200
        assert login_ok.json()["data"]["account"]["username"] == creator_acct["username"]

        login_bad = client.post(
            "/api/v1/accounts/login",
            headers={"x-api-key": creator_key},
            json={"username": creator_acct["username"], "password": "bad-password"},
        )
        assert login_bad.status_code == 401

        # Rotate key, deactivate, and delete with master admin key.
        rot = client.post(
            f"/api/v1/accounts/{creator_acct['account_id']}/rotate-key",
            headers={"x-api-key": "master-secret-key"},
        )
        assert rot.status_code == 200
        rotated_key = rot.json()["data"]["api_key"]
        assert client.get("/api/v1/accounts/me", headers={"x-api-key": creator_key}).status_code == 401
        assert client.get("/api/v1/accounts/me", headers={"x-api-key": rotated_key}).status_code == 200

        deact = client.patch(
            f"/api/v1/accounts/{creator_acct['account_id']}/status",
            headers={"x-api-key": "master-secret-key"},
            json={"is_active": False},
        )
        assert deact.status_code == 200
        assert client.get("/api/v1/accounts/me", headers={"x-api-key": rotated_key}).status_code == 401

        deleted = client.delete(
            f"/api/v1/accounts/{creator_acct['account_id']}",
            headers={"x-api-key": "master-secret-key"},
        )
        assert deleted.status_code == 200


def test_cli_auto_create_list_rotate_and_delete_accounts(
    isolated_account_store, tmp_path, capsys
):
    export_csv = tmp_path / "creds.csv"
    rc = cli.run_cli(
        [
            "--auto-create-accounts",
            "3",
            "--account-prefix",
            "team",
            "--account-role",
            "creator",
            "--account-email-domain",
            "team.local",
            "--accounts-export",
            str(export_csv),
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["created_count"] == 3
    assert [a["username"] for a in payload["accounts"]] == ["team-01", "team-02", "team-03"]
    assert export_csv.is_file()
    if os.name != "nt":
        assert (export_csv.stat().st_mode & 0o777) == 0o600
    assert "team-01" in export_csv.read_text(encoding="utf-8")

    # List accounts
    assert cli.run_cli(["--list-accounts"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["total"] == 3
    assert "password" not in listed["accounts"][0]

    # Rotate key & delete
    assert cli.run_cli(["--rotate-account-key", "team-01"]) == 0
    rotated = json.loads(capsys.readouterr().out)
    assert rotated["api_key"].startswith("mpt_")

    assert cli.run_cli(["--delete-account", "team-01"]) == 0
    deleted = json.loads(capsys.readouterr().out)
    assert deleted["deleted"] is True


def test_webui_auto_create_accounts_and_account_login_gate(
    isolated_account_store, tmp_path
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

        # Auto-create 2 accounts via WebUI button!
        _widget_by_key(app.text_input, "acct_auto_prefix").set_value("agence")
        _widget_by_key(app.number_input, "acct_auto_count").set_value(2)
        app.run()
        _widget_by_key(app.button, "acct_auto_create_btn").click().run()
        assert not app.exception

        bundle = app.session_state["acct_last_created_bundle"]
        assert len(bundle) == 2
        assert [a["username"] for a in bundle] == ["agence-01", "agence-02"]

        # Now enable multi-account login gate and verify a fresh session must log in.
        test_ui["accounts_auth_enabled"] = True
        locked_app = AppTest.from_file(str(WEBUI_MAIN), default_timeout=60)
        locked_app.session_state["ui_language"] = "fr"
        locked_app.run()
        assert not locked_app.exception
        assert any(
            getattr(w, "key", "") == "mpt_webui_account_user_input"
            for w in locked_app.text_input
        )

        # Log in with the auto-created account credentials!
        first = bundle[0]
        _widget_by_key(locked_app.text_input, "mpt_webui_account_user_input").set_value(
            first["username"]
        )
        _widget_by_key(locked_app.text_input, "mpt_webui_account_pass_input").set_value(
            first["password"]
        )
        _widget_by_key(locked_app.button, "mpt_webui_account_login_btn").click().run()
        assert not locked_app.exception
        assert locked_app.session_state["mpt_webui_authenticated"] is True
        assert locked_app.session_state["mpt_webui_account"]["username"] == "agence-01"
