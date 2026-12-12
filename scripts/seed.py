"""Seed realistic customers with executemany inside one transaction."""

from __future__ import annotations

import argparse
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.core.config import load_settings
from app.core.logging import setup_logging
from app.db.connection import Database
from app.db.migrate import migrate
from app.repositories.customers import CustomerRepository


def seed_customers(db: Database, count: int) -> None:
    repo = CustomerRepository()
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    batch: list[dict] = []
    consents: list[tuple] = []
    tags = [("tag-vip", "vip"), ("tag-news", "newsletter")]
    links: list[tuple] = []
    with db.transaction() as conn:
        conn.executemany("INSERT OR IGNORE INTO tags (id, name) VALUES (?, ?)", tags)
        for index in range(count):
            created = (base + timedelta(seconds=index)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            customer_id = str(uuid.uuid4())
            batch.append(
                {
                    "id": customer_id,
                    "email": f"user{index}@example.com",
                    "first_name": "User",
                    "last_name": f"Number{index % 1000}",
                    "phone": f"+1555{index:07d}"[-12:],
                    "attributes": '{"source":"seed"}',
                    "created_at": created,
                    "updated_at": created,
                }
            )
            channel = ("email", "sms", "push")[index % 3]
            status = "opted_in" if index % 4 else "opted_out"
            consents.append((str(uuid.uuid4()), customer_id, channel, status, created))
            if index % 10 == 0:
                links.append((customer_id, "tag-vip" if index % 20 == 0 else "tag-news"))
            if len(batch) == 5000:
                repo.bulk_insert(conn, batch)
                batch.clear()
        if batch:
            repo.bulk_insert(conn, batch)
        conn.executemany(
            """
            INSERT INTO consents (id, customer_id, channel, status, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            consents,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO customer_tags (customer_id, tag_id) VALUES (?, ?)",
            links,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the marketing database")
    parser.add_argument("--customers", type=int, default=100)
    args = parser.parse_args()
    settings = load_settings()
    setup_logging(settings.log_level)
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    db = Database(settings.database_path)
    migrate(db, settings.root_dir)
    seed_customers(db, args.customers)
    with db.connection() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"]
    print(f"customers={count}")


if __name__ == "__main__":
    main()
