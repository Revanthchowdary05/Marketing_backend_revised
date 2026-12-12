"""Mock webhook simulator producing HMAC-SHA256 signed provider events."""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from app.core.clock import utcnow_text
from app.core.ids import new_id
from app.core.security import sign_webhook


def build_signed_webhook_event(
    secret: str,
    *,
    message_id: str,
    event_type: str,
    event_id: str | None = None,
    occurred_at: str | None = None,
) -> tuple[bytes, dict[str, str]]:
    payload: dict[str, Any] = {
        "event_id": event_id or f"evt_{new_id()}",
        "message_id": message_id,
        "type": event_type,
        "occurred_at": occurred_at or utcnow_text(),
    }
    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signature = sign_webhook(secret, raw_body)
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Signature": f"sha256={signature}",
    }
    return raw_body, headers


def dispatch_webhook_event(
    base_url: str,
    secret: str,
    *,
    message_id: str,
    event_type: str,
    event_id: str | None = None,
) -> dict[str, Any]:
    raw_body, headers = build_signed_webhook_event(
        secret,
        message_id=message_id,
        event_type=event_type,
        event_id=event_id,
    )
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/webhooks/events",
        data=raw_body,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))
