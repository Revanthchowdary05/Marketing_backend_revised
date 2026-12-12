"""Message job inspection, manual retry, and cancel operations."""

from __future__ import annotations

from typing import Any

from app.core.clock import utcnow_text
from app.core.errors import APIError
from app.db.connection import Database
from app.repositories.messages import MessageRepository, message_dict

repo = MessageRepository()


class MessageService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_messages(
        self,
        *,
        campaign_id: str | None = None,
        status: str | None = None,
        channel: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if limit < 1 or limit > 200:
            raise APIError(400, "bad_request", "limit must be between 1 and 200")
        with self.db.connection() as conn:
            return [
                message_dict(row)
                for row in repo.list_messages(
                    conn,
                    campaign_id=campaign_id,
                    status=status,
                    channel=channel,
                    limit=limit,
                )
            ]

    def get(self, message_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get(conn, message_id)
            if row is None:
                raise APIError(404, "not_found", "Message not found")
            return message_dict(row)

    def retry(self, message_id: str) -> dict[str, Any]:
        now = utcnow_text()
        with self.db.transaction() as conn:
            row = repo.get(conn, message_id)
            if row is None:
                raise APIError(404, "not_found", "Message not found")
            if repo.retry_message(conn, message_id, now) == 0:
                raise APIError(409, "conflict", f"Cannot retry message in status '{row['status']}'")
            updated = repo.get(conn, message_id)
        assert updated is not None
        return message_dict(updated)

    def cancel(self, message_id: str) -> dict[str, Any]:
        now = utcnow_text()
        with self.db.transaction() as conn:
            row = repo.get(conn, message_id)
            if row is None:
                raise APIError(404, "not_found", "Message not found")
            if repo.cancel_message(conn, message_id, now) == 0:
                raise APIError(409, "conflict", f"Cannot cancel message in status '{row['status']}'")
            updated = repo.get(conn, message_id)
        assert updated is not None
        return message_dict(updated)
