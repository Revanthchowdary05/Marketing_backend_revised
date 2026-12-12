"""Single source of truth for channel consent checks (used by launch snapshot and send worker)."""

from __future__ import annotations

import sqlite3

from app.repositories.consent import OPTED_IN_CUSTOMER_CLAUSE, query_customer_opted_in

__all__ = ["OPTED_IN_CUSTOMER_CLAUSE", "is_customer_opted_in"]


def is_customer_opted_in(conn: sqlite3.Connection, customer_id: str, channel: str) -> bool:
    """Return True iff the customer is not deleted and has opted_in consent for the channel."""
    return query_customer_opted_in(conn, customer_id, channel)
