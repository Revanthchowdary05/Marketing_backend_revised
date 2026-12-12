"""Scheduler maintenance ticks: due campaigns, crash recovery, completion, and extensible hooks."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from typing import Callable

from app.core.clock import add_seconds, utcnow_text
from app.core.config import Settings
from app.core.logging import get_logger
from app.db.connection import Database
from app.repositories.messages import MessageRepository
from app.services.analytics import AnalyticsService
from app.services.automation import AutomationService
from app.services.tasks import TaskService

logger = get_logger("worker.scheduler")


class Scheduler:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        *,
        worker_id: str = "worker-main",
        process_pool: ProcessPoolExecutor | None = None,
        extra_hooks: list[Callable[[], None]] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.worker_id = worker_id
        self.process_pool = process_pool
        self.msg_repo = MessageRepository()
        self.task_service = TaskService(db)
        self.automation_service = AutomationService(db)
        self.analytics_service = AnalyticsService(db, settings)
        self.extra_hooks = list(extra_hooks or [])

    def tick_sync(self) -> dict[str, int]:
        now = utcnow_text()
        stale_before = add_seconds(-self.settings.stale_lock_seconds)
        self.analytics_service.record_heartbeat(self.worker_id)
        with self.db.transaction() as conn:
            promoted = self.msg_repo.promote_due_campaigns(conn, now)
            recovered = self.msg_repo.reset_stale_sending(conn, stale_before, now)
            completed = self.msg_repo.complete_finished_campaigns(conn, now)
        overdue_alerts = self.task_service.check_overdue_tasks()
        events_processed = self.automation_service.process_pending_events()
        enrollments_advanced = self.automation_service.advance_due_enrollments()
        reports_completed = self.analytics_service.process_pending_reports(pool=self.process_pool)
        if promoted or recovered or completed or overdue_alerts or events_processed or enrollments_advanced or reports_completed:
            logger.info(
                "scheduler tick promoted=%s recovered=%s completed=%s overdue=%s events=%s enrollments=%s reports=%s",
                promoted,
                recovered,
                completed,
                overdue_alerts,
                events_processed,
                enrollments_advanced,
                reports_completed,
            )
        for hook in self.extra_hooks:
            hook()
        return {
            "promoted": promoted,
            "recovered": recovered,
            "completed": completed,
            "overdue_alerts": overdue_alerts,
            "events_processed": events_processed,
            "enrollments_advanced": enrollments_advanced,
            "reports_completed": reports_completed,
        }
