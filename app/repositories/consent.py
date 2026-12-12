"""Consent SQL helpers."""

from __future__ import annotations

import sqlite3

OPTED_IN_CUSTOMER_CLAUSE = (
    "EXISTS (SELECT 1 FROM consents cs WHERE cs.customer_id = c.id "
    "AND cs.channel = ? AND cs.status = 'opted_in')"
)


def query_customer_opted_in(conn: sqlite3.Connection, customer_id: str, channel: str) -> bool:
    row = conn.execute(
        f"""
        SELECT 1 FROM customers c
        WHERE c.id = ? AND c.deleted_at IS NULL AND {OPTED_IN_CUSTOMER_CLAUSE}
        """,
        (customer_id, channel),
    ).fetchone()
    return row is not None
