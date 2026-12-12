"""Message queue, atomic batch claim, crash recovery, and inspection SQL."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


def message_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "campaign_id": row["campaign_id"],
        "customer_id": row["customer_id"],
        "variant_id": row["variant_id"],
        "template_version_id": row["template_version_id"],
        "channel": row["channel"],
        "status": row["status"],
        "attempts": row["attempts"],
        "next_attempt_at": row["next_attempt_at"],
        "locked_at": row["locked_at"],
        "worker_id": row["worker_id"],
        "last_error": row["last_error"],
        "provider_message_id": row["provider_message_id"],
        "bounced": bool(row["bounced"]),
        "unsubscribed": bool(row["unsubscribed"]),
        "sent_at": row["sent_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class MessageRepository:
    def insert_single_message(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO messages (
                id, campaign_id, customer_id, variant_id, template_version_id,
                channel, status, next_attempt_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)
            """,
            (
                row["id"],
                row.get("campaign_id"),
                row["customer_id"],
                row.get("variant_id"),
                row.get("template_version_id"),
                row["channel"],
                row["next_attempt_at"],
                row["created_at"],
                row["updated_at"],
            ),
        )

    def claim_batch(
        self,
        conn: sqlite3.Connection,
        *,
        now: str,
        worker_id: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            UPDATE messages
            SET status = 'sending', locked_at = ?, worker_id = ?, updated_at = ?
            WHERE id IN (
                SELECT m.id FROM messages m
                LEFT JOIN campaigns cp ON cp.id = m.campaign_id
                WHERE m.status = 'queued'
                  AND m.next_attempt_at <= ?
                  AND (m.campaign_id IS NULL OR cp.status = 'running')
                ORDER BY m.next_attempt_at ASC, m.created_at ASC
                LIMIT ?
            )
            RETURNING id, campaign_id, customer_id, variant_id, template_version_id, channel, attempts
            """,
            (now, worker_id, now, now, limit),
        )
        return [dict(r) for r in rows]

    def get_delivery_context(
        self,
        conn: sqlite3.Connection,
        customer_id: str,
        template_version_id: str | None,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        cust = conn.execute(
            "SELECT * FROM customers WHERE id = ? AND deleted_at IS NULL",
            (customer_id,),
        ).fetchone()
        cust_data: dict[str, Any] | None = None
        if cust is not None:
            cust_data = {
                "id": cust["id"],
                "email": cust["email"],
                "first_name": cust["first_name"],
                "last_name": cust["last_name"],
                "phone": cust["phone"],
                "attributes": json.loads(cust["attributes"] or "{}"),
            }
        tpl_data: dict[str, Any] | None = None
        if template_version_id:
            tpl = conn.execute(
                "SELECT * FROM template_versions WHERE id = ?",
                (template_version_id,),
            ).fetchone()
            if tpl is not None:
                tpl_data = {"subject": tpl["subject"], "body": tpl["body"]}
        return cust_data, tpl_data

    def mark_sent(
        self,
        conn: sqlite3.Connection,
        message_id: str,
        *,
        provider_message_id: str | None,
        now: str,
    ) -> None:
        conn.execute(
            """
            UPDATE messages
            SET status = 'sent', attempts = attempts + 1, provider_message_id = ?,
                sent_at = ?, locked_at = NULL, worker_id = NULL, last_error = NULL, updated_at = ?
            WHERE id = ?
            """,
            (provider_message_id, now, now, message_id),
        )

    def mark_skipped(self, conn: sqlite3.Connection, message_id: str, reason: str, now: str) -> None:
        conn.execute(
            """
            UPDATE messages
            SET status = 'skipped', last_error = ?, locked_at = NULL, worker_id = NULL, updated_at = ?
            WHERE id = ?
            """,
            (reason, now, message_id),
        )

    def mark_failed(self, conn: sqlite3.Connection, message_id: str, error: str, now: str) -> None:
        conn.execute(
            """
            UPDATE messages
            SET status = 'failed', attempts = attempts + 1, last_error = ?,
                locked_at = NULL, worker_id = NULL, updated_at = ?
            WHERE id = ?
            """,
            (error, now, message_id),
        )

    def mark_retry_or_dead(
        self,
        conn: sqlite3.Connection,
        message_id: str,
        *,
        new_attempts: int,
        max_attempts: int,
        next_attempt_at: str,
        error: str,
        now: str,
    ) -> None:
        if new_attempts >= max_attempts:
            conn.execute(
                """
                UPDATE messages
                SET status = 'dead', attempts = ?, last_error = ?,
                    locked_at = NULL, worker_id = NULL, updated_at = ?
                WHERE id = ?
                """,
                (new_attempts, error, now, message_id),
            )
        else:
            conn.execute(
                """
                UPDATE messages
                SET status = 'queued', attempts = ?, next_attempt_at = ?, last_error = ?,
                    locked_at = NULL, worker_id = NULL, updated_at = ?
                WHERE id = ?
                """,
                (new_attempts, next_attempt_at, error, now, message_id),
            )

    def reset_stale_sending(self, conn: sqlite3.Connection, stale_before: str, now: str) -> int:
        cur = conn.execute(
            """
            UPDATE messages
            SET status = 'queued', locked_at = NULL, worker_id = NULL, updated_at = ?
            WHERE status = 'sending' AND locked_at IS NOT NULL AND locked_at <= ?
            """,
            (now, stale_before),
        )
        return cur.rowcount

    def promote_due_campaigns(self, conn: sqlite3.Connection, now: str) -> int:
        cur = conn.execute(
            """
            UPDATE campaigns
            SET status = 'running', version = version + 1, updated_at = ?
            WHERE status = 'scheduled' AND scheduled_at IS NOT NULL AND scheduled_at <= ?
            """,
            (now, now),
        )
        return cur.rowcount

    def complete_finished_campaigns(self, conn: sqlite3.Connection, now: str) -> int:
        cur = conn.execute(
            """
            UPDATE campaigns
            SET status = 'completed', version = version + 1, updated_at = ?
            WHERE status = 'running'
              AND NOT EXISTS (
                  SELECT 1 FROM messages m
                  WHERE m.campaign_id = campaigns.id AND m.status IN ('queued', 'sending')
              )
            """,
            (now,),
        )
        return cur.rowcount

    def list_messages(
        self,
        conn: sqlite3.Connection,
        *,
        campaign_id: str | None = None,
        status: str | None = None,
        channel: str | None = None,
        limit: int = 50,
    ) -> list[sqlite3.Row]:
        where = []
        params: list[Any] = []
        if campaign_id:
            where.append("campaign_id = ?")
            params.append(campaign_id)
        if status:
            where.append("status = ?")
            params.append(status)
        if channel:
            where.append("channel = ?")
            params.append(channel)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        params.append(limit)
        return list(
            conn.execute(
                f"SELECT * FROM messages {clause} ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            )
        )

    def get(self, conn: sqlite3.Connection, message_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()

    def retry_message(self, conn: sqlite3.Connection, message_id: str, now: str) -> int:
        cur = conn.execute(
            """
            UPDATE messages
            SET status = 'queued', attempts = 0, next_attempt_at = ?, locked_at = NULL,
                worker_id = NULL, last_error = NULL, updated_at = ?
            WHERE id = ? AND status IN ('failed', 'dead')
            """,
            (now, now, message_id),
        )
        return cur.rowcount

    def cancel_message(self, conn: sqlite3.Connection, message_id: str, now: str) -> int:
        cur = conn.execute(
            """
            UPDATE messages
            SET status = 'cancelled', locked_at = NULL, worker_id = NULL, updated_at = ?
            WHERE id = ? AND status = 'queued'
            """,
            (now, message_id),
        )
        return cur.rowcount
