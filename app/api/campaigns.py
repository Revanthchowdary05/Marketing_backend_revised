"""Campaign CRUD, launch, pause, resume, cancel, clone, and audience FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_campaigns_service, require_role
from app.schemas.api_models import CampaignCreateRequest, CampaignLaunchRequest, CampaignUpdateRequest
from app.services.campaigns import CampaignService


def build_campaign_router() -> APIRouter:
    router = APIRouter(prefix="/campaigns", tags=["campaigns"])

    @router.post("", status_code=201)
    def create_campaign(
        payload: CampaignCreateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        return campaigns.create(payload.model_dump(exclude_none=True), actor_id=user["id"])

    @router.get("")
    def list_campaigns(
        status: str | None = Query(default=None),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        return {"data": campaigns.list_campaigns(status=status)}

    @router.get("/{campaign_id}")
    def get_campaign(
        campaign_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        return campaigns.get(campaign_id)

    @router.patch("/{campaign_id}")
    def update_campaign(
        campaign_id: str,
        payload: CampaignUpdateRequest,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        return campaigns.update(campaign_id, payload.model_dump(exclude_unset=True))

    @router.post("/{campaign_id}/launch")
    def launch_campaign(
        campaign_id: str,
        payload: CampaignLaunchRequest | None = Body(default=None),
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        data = payload.model_dump(exclude_none=True) if payload is not None else {}
        return campaigns.launch(campaign_id, data)

    @router.post("/{campaign_id}/pause")
    def pause_campaign(
        campaign_id: str,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        return campaigns.transition(campaign_id, "paused")

    @router.post("/{campaign_id}/resume")
    def resume_campaign(
        campaign_id: str,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        return campaigns.transition(campaign_id, "running")

    @router.post("/{campaign_id}/cancel")
    def cancel_campaign(
        campaign_id: str,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        return campaigns.transition(campaign_id, "cancelled")

    @router.post("/{campaign_id}/clone", status_code=201)
    def clone_campaign(
        campaign_id: str,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        return campaigns.clone(campaign_id, actor_id=user["id"])

    @router.get("/{campaign_id}/audience")
    def get_audience(
        campaign_id: str,
        limit: int = Query(default=100),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        campaigns: CampaignService = Depends(get_campaigns_service),
    ) -> dict[str, Any]:
        return {"data": campaigns.list_audience(campaign_id, limit=limit)}

    return router
