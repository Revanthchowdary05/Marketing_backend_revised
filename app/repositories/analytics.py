"""Analytics aggregation, A/B queries, time series, reports, and worker heartbeats SQL."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


class AnalyticsRepository:
    def campaign_summary(self, conn: sqlite3.Connection, campaign_id: str) -> dict[str, Any]:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_messages,
                SUM(CASE WHEN status IN ('sent', 'delivered', 'opened', 'clicked') THEN 1 ELSE 0 END) AS sent_count,
                SUM(CASE WHEN status IN ('delivered', 'opened', 'clicked') THEN 1 ELSE 0 END) AS delivered_count,
                SUM(CASE WHEN status IN ('opened', 'clicked') THEN 1 ELSE 0 END) AS opened_count,
                SUM(CASE WHEN status = 'clicked' THEN 1 ELSE 0 END) AS clicked_count,
                SUM(CASE WHEN bounced = 1 THEN 1 ELSE 0 END) AS bounced_count,
                SUM(CASE WHEN unsubscribed = 1 THEN 1 ELSE 0 END) AS unsubscribed_count,
                SUM(CASE WHEN status IN ('failed', 'dead') THEN 1 ELSE 0 END) AS failed_count,
                SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) AS skipped_count
            FROM messages
            WHERE campaign_id = ?
            """,
            (campaign_id,),
        ).fetchone()
        assert row is not None
        return {k: int(row[k] or 0) for k in row.keys()}

    def variant_breakdown(self, conn: sqlite3.Connection, campaign_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT
                cv.id AS variant_id,
                cv.name AS variant_name,
                cv.traffic_pct,
                COUNT(m.id) AS total_messages,
                SUM(CASE WHEN m.status IN ('sent', 'delivered', 'opened', 'clicked') THEN 1 ELSE 0 END) AS sent_count,
                SUM(CASE WHEN m.status IN ('delivered', 'opened', 'clicked') THEN 1 ELSE 0 END) AS delivered_count,
                SUM(CASE WHEN m.status IN ('opened', 'clicked') THEN 1 ELSE 0 END) AS opened_count,
                SUM(CASE WHEN m.status = 'clicked' THEN 1 ELSE 0 END) AS clicked_count
            FROM campaign_variants cv
            LEFT JOIN messages m ON m.variant_id = cv.id AND m.campaign_id = cv.campaign_id
            WHERE cv.campaign_id = ?
            GROUP BY cv.id, cv.name, cv.traffic_pct
            ORDER BY cv.name ASC
            """,
            (campaign_id,),
        )
        return [
            {
                "variant_id": r["variant_id"],
                "variant_name": r["variant_name"],
                "traffic_pct": int(r["traffic_pct"]),
                "total_messages": int(r["total_messages"] or 0),
                "sent_count": int(r["sent_count"] or 0),
                "delivered_count": int(r["delivered_count"] or 0),
                "opened_count": int(r["opened_count"] or 0),
                "clicked_count": int(r["clicked_count"] or 0),
            }
            for r in rows
        ]

    def timeseries_buckets(
        self, conn: sqlite3.Connection, campaign_id: str, interval: str
    ) -> list[dict[str, Any]]:
        fmt = "%Y-%m-%dT%H:00:00Z" if interval == "hour" else "%Y-%m-%d"
        rows = conn.execute(
            """
            SELECT
                strftime(?, COALESCE(sent_at, created_at)) AS bucket,
                COUNT(*) AS total,
                SUM(CASE WHEN status IN ('delivered', 'opened', 'clicked') THEN 1 ELSE 0 END) AS delivered,
                SUM(CASE WHEN status IN ('opened', 'clicked') THEN 1 ELSE 0 END) AS opened,
                SUM(CASE WHEN status = 'clicked' THEN 1 ELSE 0 END) AS clicked
            FROM messages
            WHERE campaign_id = ?
            GROUP BY bucket
            ORDER BY bucket ASC
            """,
            (fmt, campaign_id),
        )
        return [
            {
                "bucket": r["bucket"],
                "total": int(r["total"] or 0),
                "delivered": int(r["delivered"] or 0),
                "opened": int(r["opened"] or 0),
                "clicked": int(r["clicked"] or 0),
            }
            for r in rows
        ]

    def customer_engagement_counts(self, conn: sqlite3.Connection, customer_id: str) -> dict[str, int]:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_messages,
                SUM(CASE WHEN status IN ('delivered', 'opened', 'clicked') THEN 1 ELSE 0 END) AS delivered,
                SUM(CASE WHEN status IN ('opened', 'clicked') THEN 1 ELSE 0 END) AS opened,
                SUM(CASE WHEN status = 'clicked' THEN 1 ELSE 0 END) AS clicked,
                SUM(CASE WHEN bounced = 1 THEN 1 ELSE 0 END) AS bounced,
                SUM(CASE WHEN unsubscribed = 1 THEN 1 ELSE 0 END) AS unsubscribed
            FROM messages
            WHERE customer_id = ?
            """,
            (customer_id,),
        ).fetchone()
        assert row is not None
        return {k: int(row[k] or 0) for k in row.keys()}

    def all_customer_engagement_counts(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT
                c.id AS customer_id,
                c.email,
                COUNT(m.id) AS total_messages,
                SUM(CASE WHEN m.status IN ('delivered', 'opened', 'clicked') THEN 1 ELSE 0 END) AS delivered,
                SUM(CASE WHEN m.status IN ('opened', 'clicked') THEN 1 ELSE 0 END) AS opened,
                SUM(CASE WHEN m.status = 'clicked' THEN 1 ELSE 0 END) AS clicked,
                SUM(CASE WHEN m.bounced = 1 THEN 1 ELSE 0 END) AS bounced,
                SUM(CASE WHEN m.unsubscribed = 1 THEN 1 ELSE 0 END) AS unsubscribed
            FROM customers c
            LEFT JOIN messages m ON m.customer_id = c.id
            WHERE c.deleted_at IS NULL
            GROUP BY c.id, c.email
            ORDER BY c.created_at DESC
            LIMIT 5000
            """
        )
        return [
            {
                "customer_id": r["customer_id"],
                "email": r["email"],
                "total_messages": int(r["total_messages"] or 0),
                "delivered": int(r["delivered"] or 0),
                "opened": int(r["opened"] or 0),
                "clicked": int(r["clicked"] or 0),
                "bounced": int(r["bounced"] or 0),
                "unsubscribed": int(r["unsubscribed"] or 0),
            }
            for r in rows
        ]

    def insert_report(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO reports (id, report_type, status, params, file_path, created_by, created_at, updated_at)
            VALUES (?, ?, 'pending', ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["report_type"],
                json.dumps(row["params"], separators=(",", ":")),
                row["file_path"],
                row.get("created_by"),
                row["created_at"],
                row["updated_at"],
            ),
        )

    def get_report(self, conn: sqlite3.Connection, report_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()

    def list_reports(self, conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
        return list(conn.execute("SELECT * FROM reports ORDER BY created_at DESC LIMIT ?", (limit,)))

    def claim_pending_reports(self, conn: sqlite3.Connection, now: str, limit: int = 4) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            UPDATE reports
            SET status = 'running', updated_at = ?
            WHERE id IN (
                SELECT id FROM reports WHERE status = 'pending' ORDER BY created_at ASC LIMIT ?
            )
            RETURNING id, report_type, params, file_path
            """,
            (now, limit),
        )
        return [dict(r) for r in rows]

    def complete_report(self, conn: sqlite3.Connection, report_id: str, file_path: str, now: str) -> None:
        conn.execute(
            """
            UPDATE reports
            SET status = 'completed', file_path = ?, updated_at = ?, completed_at = ?
            WHERE id = ?
            """,
            (file_path, now, now, report_id),
        )

    def fail_report(self, conn: sqlite3.Connection, report_id: str, error: str, now: str) -> None:
        conn.execute(
            """
            UPDATE reports
            SET status = 'failed', error_message = ?, updated_at = ?, completed_at = ?
            WHERE id = ?
            """,
            (error, now, now, report_id),
        )

    def upsert_heartbeat(
        self, conn: sqlite3.Connection, worker_id: str, last_seen_at: str, pid: int, meta: dict[str, Any]
    ) -> None:
        conn.execute(
            """
            INSERT INTO worker_heartbeats (worker_id, last_seen_at, pid, meta)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(worker_id) DO UPDATE SET
                last_seen_at = excluded.last_seen_at,
                pid = excluded.pid,
                meta = excluded.meta
            """,
            (worker_id, last_seen_at, pid, json.dumps(meta, separators=(",", ":"))),
        )

    def latest_heartbeat(self, conn: sqlite3.Connection) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM worker_heartbeats ORDER BY last_seen_at DESC LIMIT 1"
        ).fetchone()

    def explain_campaign_summary(self, conn: sqlite3.Connection, campaign_id: str) -> list[str]:
        rows = conn.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT status, COUNT(*) FROM messages WHERE campaign_id = ? GROUP BY status
            """,
            (campaign_id,),
        )
        return [" ".join(str(v) for v in r) for r in rows]
