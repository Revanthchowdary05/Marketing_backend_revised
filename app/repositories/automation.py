"""Domain events, sequences, steps, enrollments, and webhook ledger SQL."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


class AutomationRepository:
    def insert_domain_event(
        self,
        conn: sqlite3.Connection,
        *,
        event_id: str,
        event_type: str,
        aggregate_type: str,
        aggregate_id: str,
        payload: dict[str, Any],
        created_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO domain_events (id, event_type, aggregate_type, aggregate_id, payload, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                event_id,
                event_type,
                aggregate_type,
                aggregate_id,
                json.dumps(payload, separators=(",", ":")),
                created_at,
            ),
        )

    def list_domain_events(self, conn: sqlite3.Connection, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if status:
            rows = conn.execute(
                "SELECT * FROM domain_events WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            )
        else:
            rows = conn.execute(
                "SELECT * FROM domain_events ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        result = []
        for r in rows:
            item = dict(r)
            item["payload"] = json.loads(item["payload"] or "{}")
            result.append(item)
        return result

    def fetch_pending_events(self, conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
        return list(
            conn.execute(
                "SELECT * FROM domain_events WHERE status = 'pending' ORDER BY created_at ASC LIMIT ?",
                (limit,),
            )
        )

    def mark_event_status(self, conn: sqlite3.Connection, event_id: str, status: str, processed_at: str) -> None:
        conn.execute(
            "UPDATE domain_events SET status = ?, processed_at = ? WHERE id = ?",
            (status, processed_at, event_id),
        )

    def insert_sequence(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO sequences (id, name, trigger_event, is_active, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["name"],
                row["trigger_event"],
                1 if row.get("is_active", True) else 0,
                row.get("created_by"),
                row["created_at"],
                row["updated_at"],
            ),
        )

    def insert_step(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO sequence_steps (id, sequence_id, position, delay_minutes, channel, template_id, condition)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["sequence_id"],
                row["position"],
                row["delay_minutes"],
                row["channel"],
                row["template_id"],
                json.dumps(row["condition"], separators=(",", ":")) if row.get("condition") is not None else None,
            ),
        )

    def get_sequence(self, conn: sqlite3.Connection, sequence_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM sequences WHERE id = ?", (sequence_id,)).fetchone()

    def list_sequences(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        return list(conn.execute("SELECT * FROM sequences ORDER BY created_at DESC, id DESC"))

    def find_active_sequences_by_trigger(self, conn: sqlite3.Connection, trigger_event: str) -> list[sqlite3.Row]:
        return list(
            conn.execute(
                "SELECT * FROM sequences WHERE trigger_event = ? AND is_active = 1",
                (trigger_event,),
            )
        )

    def get_steps(self, conn: sqlite3.Connection, sequence_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM sequence_steps WHERE sequence_id = ? ORDER BY position ASC",
            (sequence_id,),
        )
        steps = []
        for r in rows:
            item = dict(r)
            item["condition"] = json.loads(item["condition"]) if item["condition"] else None
            steps.append(item)
        return steps

    def insert_enrollment_ignore(
        self,
        conn: sqlite3.Connection,
        *,
        enrollment_id: str,
        sequence_id: str,
        customer_id: str,
        next_run_at: str,
        now: str,
    ) -> int:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO sequence_enrollments (
                id, sequence_id, customer_id, current_step, next_run_at, status, created_at, updated_at
            ) VALUES (?, ?, ?, 0, ?, 'active', ?, ?)
            """,
            (enrollment_id, sequence_id, customer_id, next_run_at, now, now),
        )
        return cur.rowcount

    def list_enrollments(self, conn: sqlite3.Connection, sequence_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM sequence_enrollments WHERE sequence_id = ? ORDER BY created_at DESC",
            (sequence_id,),
        )
        return [dict(r) for r in rows]

    def fetch_due_enrollments(self, conn: sqlite3.Connection, now: str, limit: int = 50) -> list[sqlite3.Row]:
        return list(
            conn.execute(
                """
                SELECT * FROM sequence_enrollments
                WHERE status = 'active' AND next_run_at <= ?
                ORDER BY next_run_at ASC
                LIMIT ?
                """,
                (now, limit),
            )
        )

    def advance_enrollment(
        self,
        conn: sqlite3.Connection,
        enrollment_id: str,
        *,
        current_step: int,
        next_run_at: str,
        status: str,
        updated_at: str,
    ) -> None:
        conn.execute(
            """
            UPDATE sequence_enrollments
            SET current_step = ?, next_run_at = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (current_step, next_run_at, status, updated_at, enrollment_id),
        )

    def customer_matches_where(
        self, conn: sqlite3.Connection, customer_id: str, where_sql: str, params: list[Any]
    ) -> bool:
        row = conn.execute(
            f"SELECT 1 FROM customers c WHERE c.id = ? AND c.deleted_at IS NULL AND ({where_sql})",
            [customer_id] + params,
        ).fetchone()
        return row is not None


class WebhookRepository:
    def insert_event_ignore(
        self,
        conn: sqlite3.Connection,
        *,
        row_id: str,
        message_id: str,
        event_id: str,
        event_type: str,
        occurred_at: str,
        payload: dict[str, Any],
        created_at: str,
    ) -> int:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO message_events (
                id, message_id, event_id, type, occurred_at, payload, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row_id,
                message_id,
                event_id,
                event_type,
                occurred_at,
                json.dumps(payload, separators=(",", ":")),
                created_at,
            ),
        )
        return cur.rowcount

    def update_message_status(
        self, conn: sqlite3.Connection, message_id: str, status: str, updated_at: str
    ) -> None:
        conn.execute(
            "UPDATE messages SET status = ?, updated_at = ? WHERE id = ?",
            (status, updated_at, message_id),
        )

    def mark_message_bounced(
        self, conn: sqlite3.Connection, message_id: str, fail_if_active: bool, updated_at: str
    ) -> None:
        if fail_if_active:
            conn.execute(
                """
                UPDATE messages
                SET bounced = 1, status = 'failed', last_error = 'webhook bounce', updated_at = ?
                WHERE id = ?
                """,
                (updated_at, message_id),
            )
        else:
            conn.execute(
                "UPDATE messages SET bounced = 1, updated_at = ? WHERE id = ?",
                (updated_at, message_id),
            )

    def mark_message_unsubscribed(self, conn: sqlite3.Connection, message_id: str, updated_at: str) -> None:
        conn.execute(
            "UPDATE messages SET unsubscribed = 1, updated_at = ? WHERE id = ?",
            (updated_at, message_id),
        )

    def list_message_events(self, conn: sqlite3.Connection, message_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM message_events WHERE message_id = ? ORDER BY occurred_at ASC, created_at ASC",
            (message_id,),
        )
        return [dict(r) for r in rows]
