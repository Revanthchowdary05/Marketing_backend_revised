"""Campaign, variant, segment link, frozen audience, and message queue SQL."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.repositories.consent import OPTED_IN_CUSTOMER_CLAUSE
from app.segments.compiler import compile_segment_rules


def campaign_dict(
    row: sqlite3.Row,
    variants: list[dict[str, Any]] | None = None,
    segments: list[dict[str, Any]] | None = None,
    audience_count: int | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": row["id"],
        "name": row["name"],
        "channel": row["channel"],
        "status": row["status"],
        "scheduled_at": row["scheduled_at"],
        "budget": row["budget"],
        "owner_id": row["owner_id"],
        "version": row["version"],
        "parent_id": row["parent_id"],
        "launched_at": row["launched_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if variants is not None:
        data["variants"] = variants
    if segments is not None:
        data["segments"] = segments
    if audience_count is not None:
        data["audience_count"] = audience_count
    return data


class CampaignRepository:
    def insert_campaign(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO campaigns (
                id, name, channel, status, scheduled_at, budget, owner_id, version, parent_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["name"],
                row["channel"],
                row["status"],
                row.get("scheduled_at"),
                row.get("budget", 0.0),
                row.get("owner_id"),
                row.get("version", 1),
                row.get("parent_id"),
                row["created_at"],
                row["updated_at"],
            ),
        )

    def insert_variant(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO campaign_variants (id, campaign_id, name, template_version_id, traffic_pct)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["campaign_id"],
                row["name"],
                row["template_version_id"],
                row["traffic_pct"],
            ),
        )

    def insert_segment_link(
        self, conn: sqlite3.Connection, campaign_id: str, segment_id: str, is_exclusion: bool
    ) -> None:
        conn.execute(
            """
            INSERT INTO campaign_segments (campaign_id, segment_id, is_exclusion)
            VALUES (?, ?, ?)
            """,
            (campaign_id, segment_id, 1 if is_exclusion else 0),
        )

    def replace_variants(self, conn: sqlite3.Connection, campaign_id: str, variants: list[dict[str, Any]]) -> None:
        conn.execute("DELETE FROM campaign_variants WHERE campaign_id = ?", (campaign_id,))
        for v in variants:
            self.insert_variant(conn, v)

    def replace_segments(
        self, conn: sqlite3.Connection, campaign_id: str, links: list[tuple[str, bool]]
    ) -> None:
        conn.execute("DELETE FROM campaign_segments WHERE campaign_id = ?", (campaign_id,))
        for seg_id, is_exc in links:
            self.insert_segment_link(conn, campaign_id, seg_id, is_exc)

    def get(self, conn: sqlite3.Connection, campaign_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()

    def list_all(self, conn: sqlite3.Connection, status: str | None = None) -> list[sqlite3.Row]:
        if status:
            return list(
                conn.execute(
                    "SELECT * FROM campaigns WHERE status = ? ORDER BY created_at DESC, id DESC",
                    (status,),
                )
            )
        return list(conn.execute("SELECT * FROM campaigns ORDER BY created_at DESC, id DESC"))

    def get_variants(self, conn: sqlite3.Connection, campaign_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM campaign_variants WHERE campaign_id = ? ORDER BY id ASC",
            (campaign_id,),
        )
        return [
            {
                "id": r["id"],
                "campaign_id": r["campaign_id"],
                "name": r["name"],
                "template_version_id": r["template_version_id"],
                "traffic_pct": r["traffic_pct"],
            }
            for r in rows
        ]

    def get_segment_links(self, conn: sqlite3.Connection, campaign_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT cs.segment_id, cs.is_exclusion, s.name, s.rules
            FROM campaign_segments cs
            JOIN segments s ON s.id = cs.segment_id
            WHERE cs.campaign_id = ?
            ORDER BY cs.is_exclusion ASC, s.name ASC
            """,
            (campaign_id,),
        )
        return [
            {
                "segment_id": r["segment_id"],
                "name": r["name"],
                "is_exclusion": bool(r["is_exclusion"]),
                "rules": json.loads(r["rules"]),
            }
            for r in rows
        ]

    def update_fields(self, conn: sqlite3.Connection, campaign_id: str, fields: dict[str, Any]) -> int:
        assignments = [f"{k} = ?" for k in fields]
        params = list(fields.values()) + [campaign_id]
        cur = conn.execute(f"UPDATE campaigns SET {', '.join(assignments)} WHERE id = ?", params)
        return cur.rowcount

    def transition_status_optimistic(
        self,
        conn: sqlite3.Connection,
        campaign_id: str,
        *,
        expected_version: int,
        expected_status: str,
        new_status: str,
        updated_at: str,
        launched_at: str | None = None,
    ) -> int:
        if launched_at is not None:
            cur = conn.execute(
                """
                UPDATE campaigns
                SET status = ?, version = version + 1, launched_at = ?, updated_at = ?
                WHERE id = ? AND version = ? AND status = ?
                """,
                (new_status, launched_at, updated_at, campaign_id, expected_version, expected_status),
            )
        else:
            cur = conn.execute(
                """
                UPDATE campaigns
                SET status = ?, version = version + 1, updated_at = ?
                WHERE id = ? AND version = ? AND status = ?
                """,
                (new_status, updated_at, campaign_id, expected_version, expected_status),
            )
        return cur.rowcount

    def compute_opted_in_audience_ids(
        self,
        conn: sqlite3.Connection,
        *,
        channel: str,
        include_rules: list[dict[str, Any]],
        exclude_rules: list[dict[str, Any]],
    ) -> list[str]:
        included_ids: set[str] = set()
        for rule in include_rules:
            where_sql, params = compile_segment_rules(rule)
            rows = conn.execute(
                f"""
                SELECT c.id FROM customers c
                WHERE c.deleted_at IS NULL
                  AND {OPTED_IN_CUSTOMER_CLAUSE}
                  AND ({where_sql})
                """,
                [channel] + params,
            )
            for row in rows:
                included_ids.add(str(row["id"]))

        if exclude_rules and included_ids:
            excluded_ids: set[str] = set()
            for rule in exclude_rules:
                where_sql, params = compile_segment_rules(rule)
                rows = conn.execute(
                    f"SELECT c.id FROM customers c WHERE c.deleted_at IS NULL AND ({where_sql})",
                    params,
                )
                for row in rows:
                    excluded_ids.add(str(row["id"]))
            included_ids -= excluded_ids

        return sorted(included_ids)

    def insert_audience_batch(
        self,
        conn: sqlite3.Connection,
        rows: list[tuple[str, str, str, str]],
    ) -> None:
        conn.executemany(
            """
            INSERT INTO campaign_audience (campaign_id, customer_id, variant_id, created_at)
            VALUES (?, ?, ?, ?)
            """,
            rows,
        )

    def insert_messages_batch(
        self,
        conn: sqlite3.Connection,
        rows: list[tuple[str, str, str, str, str, str, str, str, str, str]],
    ) -> None:
        conn.executemany(
            """
            INSERT INTO messages (
                id, campaign_id, customer_id, variant_id, template_version_id,
                channel, status, next_attempt_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)
            """,
            rows,
        )

    def cancel_queued_messages(self, conn: sqlite3.Connection, campaign_id: str, updated_at: str) -> None:
        conn.execute(
            """
            UPDATE messages
            SET status = 'cancelled', updated_at = ?
            WHERE campaign_id = ? AND status = 'queued'
            """,
            (updated_at, campaign_id),
        )

    def count_audience(self, conn: sqlite3.Connection, campaign_id: str) -> int:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM campaign_audience WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        return int(row["n"]) if row else 0

    def list_audience(self, conn: sqlite3.Connection, campaign_id: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT ca.campaign_id, ca.customer_id, ca.variant_id, ca.created_at,
                   c.email, c.first_name, c.last_name, cv.name AS variant_name
            FROM campaign_audience ca
            JOIN customers c ON c.id = ca.customer_id
            JOIN campaign_variants cv ON cv.id = ca.variant_id
            WHERE ca.campaign_id = ?
            ORDER BY ca.customer_id ASC
            LIMIT ?
            """,
            (campaign_id, limit),
        )
        return [dict(r) for r in rows]
