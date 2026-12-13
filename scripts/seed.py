"""Seed realistic customers with executemany inside one transaction."""

from __future__ import annotations

import argparse
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.clock import add_days, utcnow_text
from app.core.config import load_settings
from app.core.logging import setup_logging
from app.core.security import hash_password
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


def seed_sample_workspace(db: Database) -> None:
    """Create sample users (all 4 roles), segment, template, draft campaign, and task."""
    now = utcnow_text()
    with db.transaction() as conn:
        user_ids: dict[str, str] = {}
        for role in ("admin", "manager", "marketer", "viewer"):
            email = f"{role}@marketing.local"
            existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if existing:
                user_ids[role] = str(existing["id"])
                continue
            uid = str(uuid.uuid4())
            user_ids[role] = uid
            conn.execute(
                """
                INSERT INTO users (id, email, full_name, password_hash, role, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (uid, email, f"Sample {role.title()}", hash_password("Password123!"), role, now, now),
            )

        seg_row = conn.execute("SELECT id FROM segments WHERE name = 'VIP Email Subscribers'").fetchone()
        if seg_row:
            seg_id = str(seg_row["id"])
        else:
            seg_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO segments (id, name, description, rules, created_by, created_at, updated_at)
                VALUES (?, 'VIP Email Subscribers', 'VIP customers opted into email', ?, ?, ?, ?)
                """,
                (
                    seg_id,
                    '{"op":"AND","conditions":[{"field":"tag","operator":"eq","value":"vip"},{"field":"consent.email","operator":"eq","value":"opted_in"}]}',
                    user_ids["marketer"],
                    now,
                    now,
                ),
            )

        tpl_row = conn.execute("SELECT id FROM templates WHERE name = 'Sample Welcome Email'").fetchone()
        if tpl_row:
            tpl_id = str(tpl_row["id"])
            ver_id = str(
                conn.execute(
                    "SELECT id FROM template_versions WHERE template_id = ? ORDER BY version DESC LIMIT 1",
                    (tpl_id,),
                ).fetchone()["id"]
            )
        else:
            tpl_id = str(uuid.uuid4())
            ver_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO templates (id, name, channel, current_version, created_by, created_at, updated_at)
                VALUES (?, 'Sample Welcome Email', 'email', 1, ?, ?, ?)
                """,
                (tpl_id, user_ids["marketer"], now, now),
            )
            conn.execute(
                """
                INSERT INTO template_versions (id, template_id, version, subject, body, created_by, created_at)
                VALUES (?, ?, 1, 'Hello {{first_name}}', 'Welcome to our spring campaign, {{first_name}}!', ?, ?)
                """,
                (ver_id, tpl_id, user_ids["marketer"], now),
            )

        camp_row = conn.execute("SELECT id FROM campaigns WHERE name = 'Sample Spring Campaign'").fetchone()
        if camp_row:
            camp_id = str(camp_row["id"])
        else:
            camp_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO campaigns (id, name, channel, status, budget, owner_id, version, created_at, updated_at)
                VALUES (?, 'Sample Spring Campaign', 'email', 'draft', 1000.0, ?, 1, ?, ?)
                """,
                (camp_id, user_ids["marketer"], now, now),
            )
            conn.execute(
                """
                INSERT INTO campaign_variants (id, campaign_id, name, template_version_id, traffic_pct)
                VALUES (?, ?, 'A', ?, 100)
                """,
                (str(uuid.uuid4()), camp_id, ver_id),
            )
            conn.execute(
                "INSERT INTO campaign_segments (campaign_id, segment_id, is_exclusion) VALUES (?, ?, 0)",
                (camp_id, seg_id),
            )

        existing_task = conn.execute(
            "SELECT id FROM tasks WHERE title = 'Review Spring Campaign Copy'"
        ).fetchone()
        if not existing_task:
            conn.execute(
                """
                INSERT INTO tasks (id, title, description, status, priority, due_date, assignee_id, campaign_id, created_by, created_at, updated_at)
                VALUES (?, 'Review Spring Campaign Copy', 'Verify subject lines and UTM links', 'todo', 'high', ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), add_days(2), user_ids["manager"], camp_id, user_ids["marketer"], now, now),
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the marketing database")
    parser.add_argument("--customers", type=int, default=100)
    parser.add_argument("--skip-workspace", action="store_true")
    args = parser.parse_args()
    settings = load_settings()
    setup_logging(settings.log_level)
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    db = Database(settings.database_path)
    migrate(db, settings.root_dir)
    if not args.skip_workspace:
        seed_sample_workspace(db)
    seed_customers(db, args.customers)
    with db.connection() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"]
    print(f"customers={count}")


if __name__ == "__main__":
    main()
