"""SQLAlchemy 2.x declarative ORM models for all marketing operations tables."""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class AppMeta(Base):
    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    first_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    last_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes: Mapped[str] = mapped_column(Text, nullable=False, server_default="{}")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    deleted_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("idx_customers_email_active", "email", unique=True, sqlite_where=text("deleted_at IS NULL")),
        Index("idx_customers_created_id", "created_at", "id", sqlite_where=text("deleted_at IS NULL")),
        Index("idx_customers_email_sort", "email", "id", sqlite_where=text("deleted_at IS NULL")),
        Index("idx_customers_last_name_sort", "last_name", "id", sqlite_where=text("deleted_at IS NULL")),
    )


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)


class CustomerTag(Base):
    __tablename__ = "customer_tags"

    customer_id: Mapped[str] = mapped_column(Text, ForeignKey("customers.id"), nullable=False)
    tag_id: Mapped[str] = mapped_column(Text, ForeignKey("tags.id"), nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint("customer_id", "tag_id"),
        Index("idx_customer_tags_tag", "tag_id"),
    )


class Consent(Base):
    __tablename__ = "consents"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    customer_id: Mapped[str] = mapped_column(Text, ForeignKey("customers.id"), nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("channel IN ('email', 'sms', 'push')", name="ck_consents_channel"),
        CheckConstraint("status IN ('opted_in', 'opted_out')", name="ck_consents_status"),
        UniqueConstraint("customer_id", "channel", name="uq_consents_customer_channel"),
        Index("idx_consents_customer", "customer_id"),
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    full_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("role IN ('admin', 'manager', 'marketer', 'viewer')", name="ck_users_role"),
    )


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    revoked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (Index("idx_refresh_tokens_user", "user_id"),)


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    owner_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    prefix: Mapped[str] = mapped_column(Text, nullable=False)
    key_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    revoked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    last_used_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("idx_api_keys_prefix", "prefix"),
        Index("idx_api_keys_owner", "owner_id"),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    actor_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[str] = mapped_column("metadata", Text, nullable=False, server_default="{}")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index("idx_audit_logs_target", "target_type", "target_id"),
        Index("idx_audit_logs_created", text("created_at DESC")),
    )


class Segment(Base):
    __tablename__ = "segments"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    rules: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class Template(Base):
    __tablename__ = "templates"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (CheckConstraint("channel IN ('email', 'sms', 'push')", name="ck_templates_channel"),)


class TemplateVersion(Base):
    __tablename__ = "template_versions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    template_id: Mapped[str] = mapped_column(Text, ForeignKey("templates.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("template_id", "version", name="uq_template_version"),
        Index("idx_template_versions_tpl", "template_id", text("version DESC")),
    )


class ImportJob(Base):
    __tablename__ = "import_jobs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    ok_rows: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error_rows: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    source_file: Mapped[str] = mapped_column(Text, nullable=False)
    error_file: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    completed_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')", name="ck_import_jobs_status"),
        Index("idx_import_jobs_created", text("created_at DESC")),
    )


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    scheduled_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    budget: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    owner_id: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    parent_id: Mapped[str | None] = mapped_column(Text, ForeignKey("campaigns.id"), nullable=True)
    launched_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("channel IN ('email', 'sms', 'push')", name="ck_campaigns_channel"),
        CheckConstraint(
            "status IN ('draft', 'scheduled', 'running', 'paused', 'completed', 'cancelled')",
            name="ck_campaigns_status",
        ),
        Index("idx_campaigns_status_sched", "status", "scheduled_at"),
    )


class CampaignVariant(Base):
    __tablename__ = "campaign_variants"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    campaign_id: Mapped[str] = mapped_column(Text, ForeignKey("campaigns.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False, server_default="default")
    template_version_id: Mapped[str] = mapped_column(Text, ForeignKey("template_versions.id"), nullable=False)
    traffic_pct: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("traffic_pct > 0 AND traffic_pct <= 100", name="ck_variant_traffic"),
        Index("idx_campaign_variants_campaign", "campaign_id"),
    )


class CampaignSegment(Base):
    __tablename__ = "campaign_segments"

    campaign_id: Mapped[str] = mapped_column(Text, ForeignKey("campaigns.id"), nullable=False)
    segment_id: Mapped[str] = mapped_column(Text, ForeignKey("segments.id"), nullable=False)
    is_exclusion: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    __table_args__ = (
        PrimaryKeyConstraint("campaign_id", "segment_id"),
        CheckConstraint("is_exclusion IN (0, 1)", name="ck_campaign_seg_exc"),
    )


class CampaignAudience(Base):
    __tablename__ = "campaign_audience"

    campaign_id: Mapped[str] = mapped_column(Text, ForeignKey("campaigns.id"), nullable=False)
    customer_id: Mapped[str] = mapped_column(Text, ForeignKey("customers.id"), nullable=False)
    variant_id: Mapped[str] = mapped_column(Text, ForeignKey("campaign_variants.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (PrimaryKeyConstraint("campaign_id", "customer_id"),)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    campaign_id: Mapped[str | None] = mapped_column(Text, ForeignKey("campaigns.id"), nullable=True)
    customer_id: Mapped[str] = mapped_column(Text, ForeignKey("customers.id"), nullable=False)
    variant_id: Mapped[str | None] = mapped_column(Text, ForeignKey("campaign_variants.id"), nullable=True)
    template_version_id: Mapped[str | None] = mapped_column(Text, ForeignKey("template_versions.id"), nullable=True)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_attempt_at: Mapped[str] = mapped_column(Text, nullable=False)
    locked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    worker_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    bounced: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    unsubscribed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    sent_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("channel IN ('email', 'sms', 'push')", name="ck_messages_channel"),
        CheckConstraint(
            "status IN ('queued', 'sending', 'sent', 'delivered', 'opened', 'clicked', 'failed', 'dead', 'skipped', 'cancelled')",
            name="ck_messages_status",
        ),
        UniqueConstraint("campaign_id", "customer_id", name="uq_messages_campaign_customer"),
        Index("idx_messages_claim", "status", "next_attempt_at"),
        Index("idx_messages_campaign_status", "campaign_id", "status"),
        Index("idx_messages_customer", "customer_id"),
        Index("idx_messages_variant_status", "campaign_id", "variant_id", "status"),
        Index("idx_messages_campaign_sent_at", "campaign_id", "sent_at", "status"),
    )


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    status: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(Text, nullable=False)
    due_date: Mapped[str | None] = mapped_column(Text, nullable=True)
    assignee_id: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    campaign_id: Mapped[str | None] = mapped_column(Text, ForeignKey("campaigns.id"), nullable=True)
    parent_task_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tasks.id"), nullable=True)
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("status IN ('todo', 'in_progress', 'blocked', 'done')", name="ck_tasks_status"),
        CheckConstraint("priority IN ('low', 'medium', 'high', 'urgent')", name="ck_tasks_priority"),
        Index("idx_tasks_assignee_status", "assignee_id", "status"),
        Index("idx_tasks_due_date", "due_date"),
        Index("idx_tasks_campaign", "campaign_id"),
        Index("idx_tasks_parent", "parent_task_id"),
    )


class TaskDependency(Base):
    __tablename__ = "task_dependencies"

    task_id: Mapped[str] = mapped_column(Text, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    depends_on_id: Mapped[str] = mapped_column(Text, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)

    __table_args__ = (PrimaryKeyConstraint("task_id", "depends_on_id"),)


class TaskComment(Base):
    __tablename__ = "task_comments"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    task_id: Mapped[str] = mapped_column(Text, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    author_id: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (Index("idx_task_comments_task", "task_id", "created_at"),)


class TaskActivity(Base):
    __tablename__ = "task_activity"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    task_id: Mapped[str] = mapped_column(Text, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    field: Mapped[str] = mapped_column(Text, nullable=False)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (Index("idx_task_activity_task", "task_id", "created_at"),)


class TaskTemplate(Base):
    __tablename__ = "task_templates"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class TaskTemplateItem(Base):
    __tablename__ = "task_template_items"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    template_id: Mapped[str] = mapped_column(Text, ForeignKey("task_templates.id", ondelete="CASCADE"), nullable=False)
    item_key: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    priority: Mapped[str] = mapped_column(Text, nullable=False)
    due_offset_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    parent_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    depends_on_keys: Mapped[str] = mapped_column(Text, nullable=False, server_default="[]")

    __table_args__ = (
        CheckConstraint("priority IN ('low', 'medium', 'high', 'urgent')", name="ck_tpl_item_priority"),
        UniqueConstraint("template_id", "item_key", name="uq_tpl_item_key"),
    )


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"), nullable=False)
    task_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    ref: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    read_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("task_id", "kind", "ref", name="uq_notifications_dedup"),
        Index("idx_notifications_user", "user_id", "read_at", text("created_at DESC")),
    )


class DomainEvent(Base):
    __tablename__ = "domain_events"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    aggregate_type: Mapped[str] = mapped_column(Text, nullable=False)
    aggregate_id: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False, server_default="{}")
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    processed_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('pending', 'processed', 'failed')", name="ck_domain_events_status"),
        Index("idx_domain_events_status", "status", "created_at"),
    )


class MessageEvent(Base):
    __tablename__ = "message_events"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    message_id: Mapped[str] = mapped_column(Text, ForeignKey("messages.id", ondelete="CASCADE"), nullable=False)
    event_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False, server_default="{}")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "type IN ('delivered', 'opened', 'clicked', 'bounced', 'unsubscribed')",
            name="ck_message_events_type",
        ),
        Index("idx_message_events_msg", "message_id", "occurred_at"),
    )


class Sequence(Base):
    __tablename__ = "sequences"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    trigger_event: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (Index("idx_sequences_trigger", "trigger_event", "is_active"),)


class SequenceStep(Base):
    __tablename__ = "sequence_steps"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    sequence_id: Mapped[str] = mapped_column(Text, ForeignKey("sequences.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    delay_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    template_id: Mapped[str] = mapped_column(Text, ForeignKey("templates.id"), nullable=False)
    condition: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("channel IN ('email', 'sms', 'push')", name="ck_seq_step_channel"),
        UniqueConstraint("sequence_id", "position", name="uq_seq_step_pos"),
    )


class SequenceEnrollment(Base):
    __tablename__ = "sequence_enrollments"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    sequence_id: Mapped[str] = mapped_column(Text, ForeignKey("sequences.id", ondelete="CASCADE"), nullable=False)
    customer_id: Mapped[str] = mapped_column(Text, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_run_at: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("status IN ('active', 'completed', 'cancelled')", name="ck_seq_enroll_status"),
        UniqueConstraint("sequence_id", "customer_id", name="uq_seq_enroll_customer"),
        Index("idx_sequence_enrollments_due", "status", "next_run_at"),
    )


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    report_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    params: Mapped[str] = mapped_column(Text, nullable=False, server_default="{}")
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    completed_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("report_type IN ('campaign_summary', 'engagement_scores')", name="ck_reports_type"),
        CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')", name="ck_reports_status"),
        Index("idx_reports_status", "status", "created_at"),
    )


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(Text, primary_key=True)
    last_seen_at: Mapped[str] = mapped_column(Text, nullable=False)
    pid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta: Mapped[str] = mapped_column(Text, nullable=False, server_default="{}")
