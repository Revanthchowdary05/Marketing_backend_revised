"""Scheduler maintenance ticks: due campaigns, crash recovery, completion, and extensible hooks."""

from __future__ import annotations

from typing import Callable

from app.core.clock import add_seconds, utcnow_text
from app.core.config import Settings
from app.core.logging import get_logger
from app.db.connection import Database
from app.repositories.messages import MessageRepository
from app.services.tasks import TaskService

logger = get_logger("worker.scheduler")


class Scheduler:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        *,
        worker_id: str = "worker-main",
        extra_hooks: list[Callable[[], None]] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.worker_id = worker_id
        self.msg_repo = MessageRepository()
        self.task_service = TaskService(db)
        self.extra_hooks = list(extra_hooks or [])

    def tick_sync(self) -> dict[str, int]:
        now = utcnow_text()
        stale_before = add_seconds(-self.settings.stale_lock_seconds)
        with self.db.transaction() as conn:
            promoted = self.msg_repo.promote_due_campaigns(conn, now)
            recovered = self.msg_repo.reset_stale_sending(conn, stale_before, now)
            completed = self.msg_repo.complete_finished_campaigns(conn, now)
        overdue_alerts = self.task_service.check_overdue_tasks()
        if promoted or recovered or completed or overdue_alerts:
            logger.info(
                "scheduler tick promoted=%s recovered=%s completed=%s overdue_alerts=%s",
                promoted,
                recovered,
                completed,
                overdue_alerts,
            )
        for hook in self.extra_hooks:
            hook()
        return {
            "promoted": promoted,
            "recovered": recovered,
            "completed": completed,
            "overdue_alerts": overdue_alerts,
        }
