"""Marketing tasks, dependencies, comments, activity, templates, and notifications.

Revision ID: 006
Revises: 005
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import op

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL CHECK (status IN ('todo', 'in_progress', 'blocked', 'done')),
            priority TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high', 'urgent')),
            due_date TEXT,
            assignee_id TEXT REFERENCES users(id),
            campaign_id TEXT REFERENCES campaigns(id),
            parent_task_id TEXT REFERENCES tasks(id),
            created_by TEXT REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX idx_tasks_assignee_status ON tasks(assignee_id, status)")
    op.execute("CREATE INDEX idx_tasks_due_date ON tasks(due_date)")
    op.execute("CREATE INDEX idx_tasks_campaign ON tasks(campaign_id)")
    op.execute("CREATE INDEX idx_tasks_parent ON tasks(parent_task_id)")
    op.execute(
        """
        CREATE TABLE task_dependencies (
            task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            depends_on_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            PRIMARY KEY (task_id, depends_on_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE task_comments (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            author_id TEXT REFERENCES users(id),
            body TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX idx_task_comments_task ON task_comments(task_id, created_at ASC)")
    op.execute(
        """
        CREATE TABLE task_activity (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            actor_id TEXT REFERENCES users(id),
            field TEXT NOT NULL,
            old_value TEXT,
            new_value TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX idx_task_activity_task ON task_activity(task_id, created_at ASC)")
    op.execute(
        """
        CREATE TABLE task_templates (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            created_by TEXT REFERENCES users(id),
            created_at TEXT NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE task_template_items (
            id TEXT PRIMARY KEY,
            template_id TEXT NOT NULL REFERENCES task_templates(id) ON DELETE CASCADE,
            item_key TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            priority TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high', 'urgent')),
            due_offset_days INTEGER NOT NULL DEFAULT 0,
            parent_key TEXT,
            depends_on_keys TEXT NOT NULL DEFAULT '[]',
            UNIQUE (template_id, item_key)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE notifications (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id),
            task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            ref TEXT NOT NULL,
            message TEXT NOT NULL,
            read_at TEXT,
            created_at TEXT NOT NULL,
            UNIQUE (task_id, kind, ref)
        )
        """
    )
    op.execute("CREATE INDEX idx_notifications_user ON notifications(user_id, read_at, created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS notifications")
    op.execute("DROP TABLE IF EXISTS task_template_items")
    op.execute("DROP TABLE IF EXISTS task_templates")
    op.execute("DROP TABLE IF EXISTS task_activity")
    op.execute("DROP TABLE IF EXISTS task_comments")
    op.execute("DROP TABLE IF EXISTS task_dependencies")
    op.execute("DROP TABLE IF EXISTS tasks")
