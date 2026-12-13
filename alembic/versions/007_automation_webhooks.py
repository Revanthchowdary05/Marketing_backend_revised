"""Domain events, message events, sequences, steps, and enrollments.

Revision ID: 007
Revises: 006
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import op

revision = "007"
down_revision = "006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE domain_events (
            id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            aggregate_type TEXT NOT NULL,
            aggregate_id TEXT NOT NULL,
            payload TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL CHECK (status IN ('pending', 'processed', 'failed')),
            created_at TEXT NOT NULL,
            processed_at TEXT
        )
        """
    )
    op.execute("CREATE INDEX idx_domain_events_status ON domain_events(status, created_at ASC)")
    op.execute(
        """
        CREATE TABLE message_events (
            id TEXT PRIMARY KEY,
            message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
            event_id TEXT NOT NULL UNIQUE,
            type TEXT NOT NULL CHECK (type IN ('delivered', 'opened', 'clicked', 'bounced', 'unsubscribed')),
            occurred_at TEXT NOT NULL,
            payload TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX idx_message_events_msg ON message_events(message_id, occurred_at ASC)")
    op.execute(
        """
        CREATE TABLE sequences (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            trigger_event TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_by TEXT REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX idx_sequences_trigger ON sequences(trigger_event, is_active)")
    op.execute(
        """
        CREATE TABLE sequence_steps (
            id TEXT PRIMARY KEY,
            sequence_id TEXT NOT NULL REFERENCES sequences(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            delay_minutes INTEGER NOT NULL DEFAULT 0,
            channel TEXT NOT NULL CHECK (channel IN ('email', 'sms', 'push')),
            template_id TEXT NOT NULL REFERENCES templates(id),
            condition TEXT,
            UNIQUE (sequence_id, position)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE sequence_enrollments (
            id TEXT PRIMARY KEY,
            sequence_id TEXT NOT NULL REFERENCES sequences(id) ON DELETE CASCADE,
            customer_id TEXT NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
            current_step INTEGER NOT NULL DEFAULT 0,
            next_run_at TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'completed', 'cancelled')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (sequence_id, customer_id)
        )
        """
    )
    op.execute("CREATE INDEX idx_sequence_enrollments_due ON sequence_enrollments(status, next_run_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sequence_enrollments")
    op.execute("DROP TABLE IF EXISTS sequence_steps")
    op.execute("DROP TABLE IF EXISTS sequences")
    op.execute("DROP TABLE IF EXISTS message_events")
    op.execute("DROP TABLE IF EXISTS domain_events")
