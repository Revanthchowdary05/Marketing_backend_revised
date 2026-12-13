"""Reports, worker heartbeats, and analytics covering indexes.

Revision ID: 008
Revises: 007
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import op

revision = "008"
down_revision = "007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE reports (
            id TEXT PRIMARY KEY,
            report_type TEXT NOT NULL CHECK (report_type IN ('campaign_summary', 'engagement_scores')),
            status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
            params TEXT NOT NULL DEFAULT '{}',
            file_path TEXT,
            error_message TEXT,
            created_by TEXT REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT
        )
        """
    )
    op.execute("CREATE INDEX idx_reports_status ON reports(status, created_at ASC)")
    op.execute(
        """
        CREATE TABLE worker_heartbeats (
            worker_id TEXT PRIMARY KEY,
            last_seen_at TEXT NOT NULL,
            pid INTEGER,
            meta TEXT NOT NULL DEFAULT '{}'
        )
        """
    )
    op.execute("CREATE INDEX idx_messages_variant_status ON messages(campaign_id, variant_id, status)")
    op.execute("CREATE INDEX idx_messages_campaign_sent_at ON messages(campaign_id, sent_at, status)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_messages_campaign_sent_at")
    op.execute("DROP INDEX IF EXISTS idx_messages_variant_status")
    op.execute("DROP TABLE IF EXISTS worker_heartbeats")
    op.execute("DROP TABLE IF EXISTS reports")
