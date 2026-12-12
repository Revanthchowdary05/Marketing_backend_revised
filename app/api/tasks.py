"""Marketing task tracking, templates, dependencies, workload, and notifications routes."""

from __future__ import annotations

from app.api.auth import ALL_ROLES, WRITER_ROLES
from app.core.http import Request, Response, Router
from app.services.tasks import TaskService


def register_task_routes(router: Router, tasks: TaskService) -> None:
    def create_task(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(status=201, body=tasks.create(request.json_body(), actor_id=actor))

    def list_tasks(request: Request) -> Response:
        return Response(
            body={
                "data": tasks.list_tasks(
                    assignee_id=request.query_one("assignee_id"),
                    status=request.query_one("status"),
                    campaign_id=request.query_one("campaign_id"),
                    parent_task_id=request.query_one("parent_task_id"),
                )
            }
        )

    def workload(_request: Request) -> Response:
        return Response(body={"data": tasks.workload()})

    def get_task(request: Request) -> Response:
        return Response(body=tasks.get(request.path_params["task_id"]))

    def update_task(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(body=tasks.update(request.path_params["task_id"], request.json_body(), actor_id=actor))

    def delete_task(request: Request) -> Response:
        return Response(body=tasks.delete(request.path_params["task_id"]))

    def add_dependency(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(
            body=tasks.add_dependency(request.path_params["task_id"], request.json_body(), actor_id=actor)
        )

    def remove_dependency(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(
            body=tasks.remove_dependency(
                request.path_params["task_id"],
                request.path_params["depends_on_id"],
                actor_id=actor,
            )
        )

    def add_comment(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(
            status=201,
            body=tasks.add_comment(request.path_params["task_id"], request.json_body(), actor_id=actor),
        )

    def list_comments(request: Request) -> Response:
        return Response(body={"data": tasks.list_comments(request.path_params["task_id"])})

    def list_activity(request: Request) -> Response:
        return Response(body={"data": tasks.list_activity(request.path_params["task_id"])})

    def create_template(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(status=201, body=tasks.create_template(request.json_body(), actor_id=actor))

    def list_templates(_request: Request) -> Response:
        return Response(body={"data": tasks.list_templates()})

    def get_template(request: Request) -> Response:
        return Response(body=tasks.get_template(request.path_params["template_id"]))

    def instantiate_template(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(
            status=201,
            body=tasks.instantiate_template(
                request.path_params["template_id"],
                request.json_body(),
                actor_id=actor,
            ),
        )

    def list_notifications(request: Request) -> Response:
        assert request.user is not None
        return Response(body={"data": tasks.list_notifications(request.user["id"])})

    def mark_notification_read(request: Request) -> Response:
        assert request.user is not None
        return Response(
            body=tasks.mark_notification_read(request.path_params["notification_id"], request.user["id"])
        )

    router.add("POST", "/tasks", create_task, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/tasks", list_tasks, auth=True, roles=ALL_ROLES)
    router.add("GET", "/tasks/workload", workload, auth=True, roles=ALL_ROLES)
    router.add("GET", "/tasks/{task_id}", get_task, auth=True, roles=ALL_ROLES)
    router.add("PATCH", "/tasks/{task_id}", update_task, auth=True, roles=WRITER_ROLES)
    router.add("DELETE", "/tasks/{task_id}", delete_task, auth=True, roles=WRITER_ROLES)
    router.add("POST", "/tasks/{task_id}/dependencies", add_dependency, auth=True, roles=WRITER_ROLES)
    router.add(
        "DELETE",
        "/tasks/{task_id}/dependencies/{depends_on_id}",
        remove_dependency,
        auth=True,
        roles=WRITER_ROLES,
    )
    router.add("POST", "/tasks/{task_id}/comments", add_comment, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/tasks/{task_id}/comments", list_comments, auth=True, roles=ALL_ROLES)
    router.add("GET", "/tasks/{task_id}/activity", list_activity, auth=True, roles=ALL_ROLES)
    router.add("POST", "/task-templates", create_template, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/task-templates", list_templates, auth=True, roles=ALL_ROLES)
    router.add("GET", "/task-templates/{template_id}", get_template, auth=True, roles=ALL_ROLES)
    router.add(
        "POST",
        "/task-templates/{template_id}/instantiate",
        instantiate_template,
        auth=True,
        roles=WRITER_ROLES,
    )
    router.add("GET", "/notifications", list_notifications, auth=True, roles=ALL_ROLES)
    router.add("POST", "/notifications/{notification_id}/read", mark_notification_read, auth=True, roles=ALL_ROLES)
