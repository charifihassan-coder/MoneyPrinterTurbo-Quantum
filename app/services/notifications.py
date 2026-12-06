"""Outbound webhook and chat notification dispatcher (generic HMAC, Discord, Slack, Telegram)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from time import sleep
from typing import Any

import requests
from loguru import logger

from app.config import config
from app.utils import pqc_crypto, url_security

_DEFAULT_TIMEOUT_SECONDS = 10
_MAX_RETRIES = 3


def compute_webhook_signature(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def compute_webhook_signature_sha512(body: bytes, secret: str) -> str:
    return f"sha512={pqc_crypto.hmac_sha512_hex(secret, body)}"


def format_notification_payload(
    webhook_url: str,
    event: str,
    task_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Adapt payload schema for Discord / Slack webhooks or return standard JSON event."""
    lowered = (webhook_url or "").lower()
    summary = (
        f"[MoneyPrinterTurbo] Event `{event}` | task=`{task_id}`"
        + (f" | error={payload['error']}" if payload.get("error") else "")
        + (
            f" | videos={len(payload['videos'])}"
            if isinstance(payload.get("videos"), list)
            else ""
        )
    )
    if "discord.com/api/webhooks" in lowered or "discordapp.com/api/webhooks" in lowered:
        return {"content": summary}
    if "hooks.slack.com/" in lowered:
        return {"text": summary}
    return {
        "event": event,
        "task_id": task_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": payload,
    }


def dispatch_task_webhook(
    event: str,
    task_id: str,
    payload: dict[str, Any],
    *,
    webhook_url: str | None = None,
    webhook_secret: str | None = None,
    timeout: int = _DEFAULT_TIMEOUT_SECONDS,
) -> bool:
    """Deliver a signed task-lifecycle webhook with SSRF protection and bounded retries.

    Never raises: notification errors must not abort or fail a video task.
    """
    target_url = (webhook_url or config.app.get("webhook_url", "") or "").strip()
    if not target_url:
        return False

    try:
        validated_url = url_security.validate_outbound_url(target_url)
    except url_security.SSRFError as exc:
        logger.warning(f"skipping blocked webhook URL for task {task_id}: {exc}")
        return False

    body_dict = format_notification_payload(validated_url, event, task_id, payload)
    body_bytes = json.dumps(body_dict, ensure_ascii=False, default=str).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "MoneyPrinterTurbo-Webhook/1.0",
        "X-MPT-Event": event,
        "X-MPT-Task-Id": task_id,
    }
    secret = (
        webhook_secret
        if webhook_secret is not None
        else str(config.app.get("webhook_secret", "") or "")
    ).strip()
    if secret:
        headers["X-MPT-Signature"] = compute_webhook_signature(body_bytes, secret)
        headers["X-MPT-Signature-SHA512"] = compute_webhook_signature_sha512(
            body_bytes, secret
        )

    if config.app.get("pqc_sign_webhooks", True):
        try:
            sig_b64, key_id = pqc_crypto.get_pqc_keystore().sign_mldsa65(body_bytes)
            headers["X-MPT-Signature-MLDSA65"] = f"mldsa65={sig_b64}"
            headers["X-MPT-PQC-Key-Id"] = key_id
        except Exception as exc:
            logger.debug(f"skipping optional ML-DSA-65 webhook signature: {exc}")

    for attempt in range(_MAX_RETRIES):
        try:
            response = requests.post(
                validated_url,
                data=body_bytes,
                headers=headers,
                timeout=timeout,
                allow_redirects=False,
                verify=bool(config.app.get("tls_verify", True)),
            )
            if 200 <= response.status_code < 300:
                logger.info(
                    f"webhook delivered: event={event}, task_id={task_id}, status={response.status_code}"
                )
                return True
            logger.warning(
                f"webhook delivery returned HTTP {response.status_code} "
                f"(attempt {attempt + 1}/{_MAX_RETRIES}): event={event}, task_id={task_id}"
            )
        except Exception as exc:
            logger.warning(
                f"webhook delivery failed (attempt {attempt + 1}/{_MAX_RETRIES}): "
                f"event={event}, task_id={task_id}, error={type(exc).__name__}"
            )
        if attempt < _MAX_RETRIES - 1 and not os.getenv("PYTEST_CURRENT_TEST"):
            sleep(0.5 * (2**attempt))

    return False
