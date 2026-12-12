"""Message template and preview HTTP routes."""

from __future__ import annotations

from app.api.auth import ALL_ROLES, WRITER_ROLES
from app.core.http import Request, Response, Router
from app.services.templates import TemplateService


def register_template_routes(router: Router, templates: TemplateService) -> None:
    def create_template(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(status=201, body=templates.create(request.json_body(), actor_id=actor))

    def list_templates(_request: Request) -> Response:
        return Response(body={"data": templates.list_templates()})

    def get_template(request: Request) -> Response:
        return Response(body=templates.get(request.path_params["template_id"]))

    def update_template(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(
            body=templates.update(request.path_params["template_id"], request.json_body(), actor_id=actor)
        )

    def list_versions(request: Request) -> Response:
        return Response(body={"data": templates.list_versions(request.path_params["template_id"])})

    def preview_template(request: Request) -> Response:
        return Response(body=templates.preview(request.path_params["template_id"], request.json_body()))

    router.add("POST", "/templates", create_template, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/templates", list_templates, auth=True, roles=ALL_ROLES)
    router.add("GET", "/templates/{template_id}", get_template, auth=True, roles=ALL_ROLES)
    router.add("PATCH", "/templates/{template_id}", update_template, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/templates/{template_id}/versions", list_versions, auth=True, roles=ALL_ROLES)
    router.add("POST", "/templates/{template_id}/preview", preview_template, auth=True, roles=ALL_ROLES)
