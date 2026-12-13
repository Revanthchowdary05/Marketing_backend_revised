"""Automation sequences and domain event FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_automation_service, require_role
from app.schemas.api_models import DomainEventRequest, SequenceCreateRequest, SequenceEnrollRequest
from app.services.automation import AutomationService


def build_automation_router() -> APIRouter:
    router = APIRouter(tags=["sequences"])

    @router.post("/sequences", status_code=201)
    def create_sequence(
        payload: SequenceCreateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        automation: AutomationService = Depends(get_automation_service),
    ) -> dict[str, Any]:
        return automation.create_sequence(payload.model_dump(), actor_id=user["id"])

    @router.get("/sequences")
    def list_sequences(
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        automation: AutomationService = Depends(get_automation_service),
    ) -> dict[str, Any]:
        return {"data": automation.list_sequences()}

    @router.get("/sequences/{sequence_id}")
    def get_sequence(
        sequence_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        automation: AutomationService = Depends(get_automation_service),
    ) -> dict[str, Any]:
        return automation.get_sequence(sequence_id)

    @router.post("/sequences/{sequence_id}/enroll", status_code=201)
    def enroll_customer(
        sequence_id: str,
        payload: SequenceEnrollRequest,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        automation: AutomationService = Depends(get_automation_service),
    ) -> dict[str, Any]:
        return automation.enroll(sequence_id, payload.customer_id)

    @router.post("/events", status_code=202, tags=["events"])
    def emit_event(
        payload: DomainEventRequest,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        automation: AutomationService = Depends(get_automation_service),
    ) -> dict[str, Any]:
        return automation.emit_event(payload.model_dump())

    @router.get("/events", tags=["events"])
    def list_events(
        status: str | None = Query(default=None),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        automation: AutomationService = Depends(get_automation_service),
    ) -> dict[str, Any]:
        return {"data": automation.list_events(status=status)}

    return router
