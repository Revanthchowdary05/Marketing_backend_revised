"""Marketing task tracking, templates, dependencies, workload, and notifications FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_tasks_service, require_role
from app.schemas.api_models import (
    TaskCommentRequest,
    TaskCreateRequest,
    TaskDependencyRequest,
    TaskTemplateCreateRequest,
    TaskTemplateInstantiateRequest,
    TaskUpdateRequest,
)
from app.services.tasks import TaskService


def build_task_router() -> APIRouter:
    router = APIRouter(tags=["tasks"])

    @router.post("/tasks", status_code=201)
    def create_task(
        payload: TaskCreateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.create(payload.model_dump(exclude_none=True), actor_id=user["id"])

    @router.get("/tasks")
    def list_tasks(
        assignee_id: str | None = Query(default=None),
        status: str | None = Query(default=None),
        campaign_id: str | None = Query(default=None),
        parent_task_id: str | None = Query(default=None),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return {
            "data": tasks.list_tasks(
                assignee_id=assignee_id,
                status=status,
                campaign_id=campaign_id,
                parent_task_id=parent_task_id,
            )
        }

    @router.get("/tasks/workload")
    def workload(
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return {"data": tasks.workload()}

    @router.get("/tasks/{task_id}")
    def get_task(
        task_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.get(task_id)

    @router.patch("/tasks/{task_id}")
    def update_task(
        task_id: str,
        payload: TaskUpdateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.update(task_id, payload.model_dump(exclude_unset=True), actor_id=user["id"])

    @router.delete("/tasks/{task_id}")
    def delete_task(
        task_id: str,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.delete(task_id)

    @router.post("/tasks/{task_id}/dependencies")
    def add_dependency(
        task_id: str,
        payload: TaskDependencyRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.add_dependency(task_id, payload.model_dump(), actor_id=user["id"])

    @router.delete("/tasks/{task_id}/dependencies/{depends_on_id}")
    def remove_dependency(
        task_id: str,
        depends_on_id: str,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.remove_dependency(task_id, depends_on_id, actor_id=user["id"])

    @router.post("/tasks/{task_id}/comments", status_code=201)
    def add_comment(
        task_id: str,
        payload: TaskCommentRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.add_comment(task_id, payload.model_dump(), actor_id=user["id"])

    @router.get("/tasks/{task_id}/comments")
    def list_comments(
        task_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return {"data": tasks.list_comments(task_id)}

    @router.get("/tasks/{task_id}/activity")
    def list_activity(
        task_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return {"data": tasks.list_activity(task_id)}

    @router.post("/task-templates", status_code=201, tags=["task-templates"])
    def create_template(
        payload: TaskTemplateCreateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.create_template(payload.model_dump(exclude_none=True), actor_id=user["id"])

    @router.get("/task-templates", tags=["task-templates"])
    def list_templates(
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return {"data": tasks.list_templates()}

    @router.get("/task-templates/{template_id}", tags=["task-templates"])
    def get_template(
        template_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.get_template(template_id)

    @router.post("/task-templates/{template_id}/instantiate", status_code=201, tags=["task-templates"])
    def instantiate_template(
        template_id: str,
        payload: TaskTemplateInstantiateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.instantiate_template(
            template_id,
            payload.model_dump(exclude_none=True),
            actor_id=user["id"],
        )

    @router.get("/notifications", tags=["notifications"])
    def list_notifications(
        user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return {"data": tasks.list_notifications(user["id"])}

    @router.post("/notifications/{notification_id}/read", tags=["notifications"])
    def mark_notification_read(
        notification_id: str,
        user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        tasks: TaskService = Depends(get_tasks_service),
    ) -> dict[str, Any]:
        return tasks.mark_notification_read(notification_id, user["id"])

    return router
