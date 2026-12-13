"""Customer SQL."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.core.errors import APIError
from app.core.ids import decode_cursor

SORTS = {
    "created_at": "c.created_at",
    "email": "c.email",
    "last_name": "c.last_name",
}


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    return json.loads(raw)


def customer_dict(
    row: sqlite3.Row,
    tags: list[str] | None = None,
    consents: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "phone": row["phone"],
        "attributes": _loads(row["attributes"]),
        "tags": tags or [],
        "consents": consents or [],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "deleted_at": row["deleted_at"],
    }


class CustomerRepository:
    def insert(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        self.bulk_insert(conn, [row])

    def bulk_insert(self, conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> None:
        conn.executemany(
            """
            INSERT INTO customers (
                id, email, first_name, last_name, phone, attributes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["id"],
                    row["email"],
                    row["first_name"],
                    row["last_name"],
                    row["phone"],
                    row["attributes"] if isinstance(row["attributes"], str) else json.dumps(row["attributes"], separators=(",", ":")),
                    row["created_at"],
                    row["updated_at"],
                )
                for row in rows
            ],
        )

    def get(self, conn: sqlite3.Connection, customer_id: str, *, include_deleted: bool = False) -> sqlite3.Row | None:
        if include_deleted:
            return conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
        return conn.execute(
            "SELECT * FROM customers WHERE id = ? AND deleted_at IS NULL",
            (customer_id,),
        ).fetchone()

    def get_by_email(self, conn: sqlite3.Connection, email: str) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM customers WHERE email = ? AND deleted_at IS NULL",
            (email,),
        ).fetchone()

    def update(self, conn: sqlite3.Connection, customer_id: str, fields: dict[str, Any]) -> None:
        assignments = []
        params: list[Any] = []
        for key, value in fields.items():
            if key == "attributes":
                value = json.dumps(value, separators=(",", ":"))
            assignments.append(f"{key} = ?")
            params.append(value)
        params.append(customer_id)
        conn.execute(
            f"UPDATE customers SET {', '.join(assignments)} WHERE id = ? AND deleted_at IS NULL",
            params,
        )

    def soft_delete(self, conn: sqlite3.Connection, customer_id: str, deleted_at: str) -> None:
        conn.execute(
            "UPDATE customers SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL",
            (deleted_at, deleted_at, customer_id),
        )

    def list_page(
        self,
        conn: sqlite3.Connection,
        *,
        limit: int,
        sort: str,
        direction: str,
        cursor: str | None,
        email: str | None,
        q: str | None,
        tag: str | None,
        created_after: str | None,
        created_before: str | None,
        consent_channel: str | None,
        consent_status: str | None,
    ) -> list[sqlite3.Row]:
        column = SORTS[sort]
        order = "ASC" if direction == "asc" else "DESC"
        comparator = ">" if direction == "asc" else "<"
        where = ["c.deleted_at IS NULL"]
        params: list[Any] = []
        if email:
            where.append("c.email = ?")
            params.append(email)
        if q:
            where.append("(c.email LIKE ? OR c.first_name LIKE ? OR c.last_name LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])
        if tag:
            where.append(
                """EXISTS (
                    SELECT 1 FROM customer_tags ct
                    JOIN tags t ON t.id = ct.tag_id
                    WHERE ct.customer_id = c.id AND t.name = ?
                )"""
            )
            params.append(tag)
        if created_after:
            where.append("c.created_at >= ?")
            params.append(created_after)
        if created_before:
            where.append("c.created_at <= ?")
            params.append(created_before)
        if consent_channel and consent_status:
            where.append(
                """EXISTS (
                    SELECT 1 FROM consents cs
                    WHERE cs.customer_id = c.id AND cs.channel = ? AND cs.status = ?
                )"""
            )
            params.extend([consent_channel, consent_status])
        if cursor:
            value, row_id = decode_cursor(cursor)
            where.append(f"({column} {comparator} ? OR ({column} = ? AND c.id {comparator} ?))")
            params.extend([value, value, row_id])
        params.append(limit + 1)
        sql = f"""
            SELECT c.* FROM customers c
            WHERE {' AND '.join(where)}
            ORDER BY {column} {order}, c.id {order}
            LIMIT ?
        """
        return list(conn.execute(sql, params))

    def ensure_tag(self, conn: sqlite3.Connection, name: str, tag_id: str) -> str:
        row = conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
        if row:
            return str(row["id"])
        conn.execute("INSERT INTO tags (id, name) VALUES (?, ?)", (tag_id, name))
        return tag_id

    def add_tag(self, conn: sqlite3.Connection, customer_id: str, tag_id: str) -> None:
        conn.execute(
            "INSERT OR IGNORE INTO customer_tags (customer_id, tag_id) VALUES (?, ?)",
            (customer_id, tag_id),
        )

    def clear_tags(self, conn: sqlite3.Connection, customer_id: str) -> None:
        conn.execute("DELETE FROM customer_tags WHERE customer_id = ?", (customer_id,))

    def touch(self, conn: sqlite3.Connection, customer_id: str, updated_at: str) -> None:
        conn.execute("UPDATE customers SET updated_at = ? WHERE id = ?", (updated_at, customer_id))

    def remove_tag(self, conn: sqlite3.Connection, customer_id: str, name: str) -> bool:
        row = conn.execute(
            """
            SELECT ct.tag_id FROM customer_tags ct
            JOIN tags t ON t.id = ct.tag_id
            WHERE ct.customer_id = ? AND t.name = ?
            """,
            (customer_id, name),
        ).fetchone()
        if row is None:
            return False
        conn.execute(
            "DELETE FROM customer_tags WHERE customer_id = ? AND tag_id = ?",
            (customer_id, row["tag_id"]),
        )
        return True

    def tags_for(self, conn: sqlite3.Connection, customer_ids: list[str]) -> dict[str, list[str]]:
        grouped = {customer_id: [] for customer_id in customer_ids}
        if not customer_ids:
            return grouped
        placeholders = ",".join("?" for _ in customer_ids)
        rows = conn.execute(
            f"""
            SELECT ct.customer_id, t.name
            FROM customer_tags ct
            JOIN tags t ON t.id = ct.tag_id
            WHERE ct.customer_id IN ({placeholders})
            ORDER BY t.name
            """,
            customer_ids,
        )
        for row in rows:
            grouped[row["customer_id"]].append(row["name"])
        return grouped

    def upsert_consent(
        self,
        conn: sqlite3.Connection,
        consent_id: str,
        customer_id: str,
        channel: str,
        status: str,
        updated_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO consents (id, customer_id, channel, status, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(customer_id, channel) DO UPDATE SET
                status = excluded.status,
                updated_at = excluded.updated_at
            """,
            (consent_id, customer_id, channel, status, updated_at),
        )

    def consents_for(self, conn: sqlite3.Connection, customer_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {customer_id: [] for customer_id in customer_ids}
        if not customer_ids:
            return grouped
        placeholders = ",".join("?" for _ in customer_ids)
        rows = conn.execute(
            f"""
            SELECT customer_id, channel, status, updated_at
            FROM consents
            WHERE customer_id IN ({placeholders})
            ORDER BY channel
            """,
            customer_ids,
        )
        for row in rows:
            grouped[row["customer_id"]].append(
                {"channel": row["channel"], "status": row["status"], "updated_at": row["updated_at"]}
            )
        return grouped

    def explain_list(self, conn: sqlite3.Connection) -> list[str]:
        rows = conn.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT c.* FROM customers c
            WHERE c.deleted_at IS NULL
            ORDER BY c.created_at DESC, c.id DESC
            LIMIT 50
            """
        )
        return [" ".join(str(value) for value in row) for row in rows]


def translate_integrity(exc: sqlite3.IntegrityError) -> APIError:
    message = str(exc).lower()
    if "email" in message or "idx_customers_email" in message:
        return APIError(409, "conflict", "A customer with this email already exists")
    return APIError(409, "conflict", "The request conflicts with existing data")
