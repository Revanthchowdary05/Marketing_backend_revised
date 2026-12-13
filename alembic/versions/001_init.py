"""Baseline marker table.

Revision ID: 001
Revises: None
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import op

revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    op.execute("INSERT OR IGNORE INTO app_meta (key, value) VALUES ('app', 'marketing-ops')")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS app_meta")
