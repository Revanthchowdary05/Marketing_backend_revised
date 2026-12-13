"""Message template and preview FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_templates_service, require_role
from app.schemas.api_models import TemplateCreateRequest, TemplatePreviewRequest, TemplateUpdateRequest
from app.services.templates import TemplateService


def build_template_router() -> APIRouter:
    router = APIRouter(prefix="/templates", tags=["templates"])

    @router.post("", status_code=201)
    def create_template(
        payload: TemplateCreateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        templates: TemplateService = Depends(get_templates_service),
    ) -> dict[str, Any]:
        return templates.create(payload.model_dump(exclude_none=True), actor_id=user["id"])

    @router.get("")
    def list_templates(
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        templates: TemplateService = Depends(get_templates_service),
    ) -> dict[str, Any]:
        return {"data": templates.list_templates()}

    @router.get("/{template_id}")
    def get_template(
        template_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        templates: TemplateService = Depends(get_templates_service),
    ) -> dict[str, Any]:
        return templates.get(template_id)

    @router.patch("/{template_id}")
    def update_template(
        template_id: str,
        payload: TemplateUpdateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        templates: TemplateService = Depends(get_templates_service),
    ) -> dict[str, Any]:
        return templates.update(template_id, payload.model_dump(exclude_unset=True), actor_id=user["id"])

    @router.get("/{template_id}/versions")
    def list_versions(
        template_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        templates: TemplateService = Depends(get_templates_service),
    ) -> dict[str, Any]:
        return {"data": templates.list_versions(template_id)}

    @router.post("/{template_id}/preview")
    def preview_template(
        template_id: str,
        payload: TemplatePreviewRequest,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        templates: TemplateService = Depends(get_templates_service),
    ) -> dict[str, Any]:
        return templates.preview(template_id, payload.model_dump(exclude_none=True))

    return router
