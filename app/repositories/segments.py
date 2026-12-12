"""Segment SQL and live rule query evaluation."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterator

from app.core.ids import decode_cursor


def segment_dict(row: sqlite3.Row, member_count: int | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "rules": json.loads(row["rules"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if member_count is not None:
        data["member_count"] = member_count
    return data


class SegmentRepository:
    def insert(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO segments (id, name, description, rules, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["name"],
                row["description"],
                json.dumps(row["rules"], separators=(",", ":")),
                row["created_by"],
                row["created_at"],
                row["updated_at"],
            ),
        )

    def get(self, conn: sqlite3.Connection, segment_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM segments WHERE id = ?", (segment_id,)).fetchone()

    def list_all(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        return list(conn.execute("SELECT * FROM segments ORDER BY created_at DESC, id DESC"))

    def update(self, conn: sqlite3.Connection, segment_id: str, fields: dict[str, Any]) -> int:
        assignments = []
        params: list[Any] = []
        for key, value in fields.items():
            if key == "rules":
                value = json.dumps(value, separators=(",", ":"))
            assignments.append(f"{key} = ?")
            params.append(value)
        params.append(segment_id)
        cur = conn.execute(f"UPDATE segments SET {', '.join(assignments)} WHERE id = ?", params)
        return cur.rowcount

    def delete(self, conn: sqlite3.Connection, segment_id: str) -> int:
        cur = conn.execute("DELETE FROM segments WHERE id = ?", (segment_id,))
        return cur.rowcount

    def count_members(self, conn: sqlite3.Connection, where_sql: str, params: list[Any]) -> int:
        row = conn.execute(
            f"SELECT COUNT(*) AS n FROM customers c WHERE c.deleted_at IS NULL AND ({where_sql})",
            params,
        ).fetchone()
        return int(row["n"]) if row else 0

    def list_members(
        self,
        conn: sqlite3.Connection,
        where_sql: str,
        params: list[Any],
        *,
        limit: int,
        cursor: str | None,
    ) -> list[sqlite3.Row]:
        sql_parts = [f"c.deleted_at IS NULL", f"({where_sql})"]
        bound = list(params)
        if cursor:
            created_at, row_id = decode_cursor(cursor)
            sql_parts.append("(c.created_at < ? OR (c.created_at = ? AND c.id < ?))")
            bound.extend([created_at, created_at, row_id])
        bound.append(limit + 1)
        sql = (
            f"SELECT c.* FROM customers c WHERE {' AND '.join(sql_parts)} "
            "ORDER BY c.created_at DESC, c.id DESC LIMIT ?"
        )
        return list(conn.execute(sql, bound))

    def iter_member_chunks(
        self,
        conn: sqlite3.Connection,
        where_sql: str | None,
        params: list[Any],
        *,
        chunk_size: int = 500,
    ) -> Iterator[list[sqlite3.Row]]:
        last_created: str | None = None
        last_id: str | None = None
        while True:
            clauses = ["c.deleted_at IS NULL"]
            bound = list(params)
            if where_sql:
                clauses.append(f"({where_sql})")
            if last_created is not None and last_id is not None:
                clauses.append("(c.created_at > ? OR (c.created_at = ? AND c.id > ?))")
                bound.extend([last_created, last_created, last_id])
            bound.append(chunk_size)
            rows = list(
                conn.execute(
                    f"SELECT c.* FROM customers c WHERE {' AND '.join(clauses)} "
                    "ORDER BY c.created_at ASC, c.id ASC LIMIT ?",
                    bound,
                )
            )
            if not rows:
                break
            yield rows
            last_created = str(rows[-1]["created_at"])
            last_id = str(rows[-1]["id"])
            if len(rows) < chunk_size:
                break
