"""Signed, idempotent, out-of-order-safe webhook receiver."""

from __future__ import annotations

from typing import Any

from app.core.clock import parse_utc, utcnow_text
from app.core.config import Settings
from app.core.errors import APIError, ValidationError
from app.core.ids import new_id
from app.core.security import verify_webhook
from app.db.connection import Database
from app.repositories.automation import WebhookRepository
from app.repositories.customers import CustomerRepository
from app.repositories.messages import MessageRepository
from app.schemas.validators import require_choice, require_str

WEBHOOK_TYPES = {"delivered", "opened", "clicked", "bounced", "unsubscribed"}
STATUS_RANK = {
    "queued": 0,
    "sending": 1,
    "sent": 2,
    "delivered": 3,
    "opened": 4,
    "clicked": 5,
}

webhook_repo = WebhookRepository()
msg_repo = MessageRepository()
cust_repo = CustomerRepository()


class WebhookService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def receive(self, raw_body: bytes, signature: str, data: dict[str, Any]) -> dict[str, Any]:
        verify_webhook(self.settings.webhook_secret, raw_body, signature)
        event_id = require_str(data, "event_id", max_len=120)
        message_id = require_str(data, "message_id", max_len=64)
        event_type = require_choice(data, "type", WEBHOOK_TYPES)
        occurred_raw = require_str(data, "occurred_at", max_len=64)
        try:
            occurred_at = parse_utc(occurred_raw).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        except ValueError as exc:
            raise ValidationError("occurred_at must be a valid ISO-8601 UTC timestamp", "occurred_at") from exc

        now = utcnow_text()
        with self.db.transaction() as conn:
            msg = msg_repo.get(conn, message_id)
            if msg is None:
                raise APIError(404, "not_found", "Message not found")

            inserted = webhook_repo.insert_event_ignore(
                conn,
                row_id=new_id(),
                message_id=message_id,
                event_id=event_id,
                event_type=event_type,
                occurred_at=occurred_at,
                payload=data,
                created_at=now,
            )
            if inserted == 0:
                return {"status": "duplicate", "applied": False, "event_id": event_id}

            current_status = str(msg["status"])
            if event_type in STATUS_RANK:
                if STATUS_RANK[event_type] > STATUS_RANK.get(current_status, -1):
                    webhook_repo.update_message_status(conn, message_id, event_type, now)
            elif event_type == "bounced":
                fail_if_active = current_status in ("queued", "sending", "sent", "delivered")
                webhook_repo.mark_message_bounced(conn, message_id, fail_if_active, now)
            elif event_type == "unsubscribed":
                webhook_repo.mark_message_unsubscribed(conn, message_id, now)
                cust_repo.upsert_consent(
                    conn,
                    new_id(),
                    str(msg["customer_id"]),
                    str(msg["channel"]),
                    "opted_out",
                    now,
                )

            updated = msg_repo.get(conn, message_id)
        assert updated is not None
        return {
            "status": "processed",
            "applied": True,
            "event_id": event_id,
            "message_status": updated["status"],
            "bounced": bool(updated["bounced"]),
            "unsubscribed": bool(updated["unsubscribed"]),
        }

    def list_message_events(self, message_id: str) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            if msg_repo.get(conn, message_id) is None:
                raise APIError(404, "not_found", "Message not found")
            return webhook_repo.list_message_events(conn, message_id)
