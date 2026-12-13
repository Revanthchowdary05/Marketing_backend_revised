"""Campaigns, variants, segments, audience snapshot, and messages queue.

Revision ID: 005
Revises: 004
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import op

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE campaigns (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            channel TEXT NOT NULL CHECK (channel IN ('email', 'sms', 'push')),
            status TEXT NOT NULL CHECK (status IN ('draft', 'scheduled', 'running', 'paused', 'completed', 'cancelled')),
            scheduled_at TEXT,
            budget REAL NOT NULL DEFAULT 0,
            owner_id TEXT REFERENCES users(id),
            version INTEGER NOT NULL DEFAULT 1,
            parent_id TEXT REFERENCES campaigns(id),
            launched_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX idx_campaigns_status_sched ON campaigns(status, scheduled_at)")
    op.execute(
        """
        CREATE TABLE campaign_variants (
            id TEXT PRIMARY KEY,
            campaign_id TEXT NOT NULL REFERENCES campaigns(id),
            name TEXT NOT NULL DEFAULT 'default',
            template_version_id TEXT NOT NULL REFERENCES template_versions(id),
            traffic_pct INTEGER NOT NULL CHECK (traffic_pct > 0 AND traffic_pct <= 100)
        )
        """
    )
    op.execute("CREATE INDEX idx_campaign_variants_campaign ON campaign_variants(campaign_id)")
    op.execute(
        """
        CREATE TABLE campaign_segments (
            campaign_id TEXT NOT NULL REFERENCES campaigns(id),
            segment_id TEXT NOT NULL REFERENCES segments(id),
            is_exclusion INTEGER NOT NULL DEFAULT 0 CHECK (is_exclusion IN (0, 1)),
            PRIMARY KEY (campaign_id, segment_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE campaign_audience (
            campaign_id TEXT NOT NULL REFERENCES campaigns(id),
            customer_id TEXT NOT NULL REFERENCES customers(id),
            variant_id TEXT NOT NULL REFERENCES campaign_variants(id),
            created_at TEXT NOT NULL,
            PRIMARY KEY (campaign_id, customer_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE messages (
            id TEXT PRIMARY KEY,
            campaign_id TEXT REFERENCES campaigns(id),
            customer_id TEXT NOT NULL REFERENCES customers(id),
            variant_id TEXT REFERENCES campaign_variants(id),
            template_version_id TEXT REFERENCES template_versions(id),
            channel TEXT NOT NULL CHECK (channel IN ('email', 'sms', 'push')),
            status TEXT NOT NULL CHECK (
                status IN ('queued', 'sending', 'sent', 'delivered', 'opened', 'clicked', 'failed', 'dead', 'skipped', 'cancelled')
            ),
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt_at TEXT NOT NULL,
            locked_at TEXT,
            worker_id TEXT,
            last_error TEXT,
            provider_message_id TEXT,
            bounced INTEGER NOT NULL DEFAULT 0,
            unsubscribed INTEGER NOT NULL DEFAULT 0,
            sent_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (campaign_id, customer_id)
        )
        """
    )
    op.execute("CREATE INDEX idx_messages_claim ON messages(status, next_attempt_at)")
    op.execute("CREATE INDEX idx_messages_campaign_status ON messages(campaign_id, status)")
    op.execute("CREATE INDEX idx_messages_customer ON messages(customer_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS messages")
    op.execute("DROP TABLE IF EXISTS campaign_audience")
    op.execute("DROP TABLE IF EXISTS campaign_segments")
    op.execute("DROP TABLE IF EXISTS campaign_variants")
    op.execute("DROP TABLE IF EXISTS campaigns")
