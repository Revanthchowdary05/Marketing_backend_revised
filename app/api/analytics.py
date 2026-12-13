"""Analytics, A/B testing, time-series, readiness, and async report FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_analytics_service, require_role
from app.schemas.api_models import ReportCreateRequest
from app.services.analytics import AnalyticsService


def build_analytics_router() -> APIRouter:
    router = APIRouter(tags=["analytics"])

    @router.get("/ready", tags=["system"])
    def readiness(analytics: AnalyticsService = Depends(get_analytics_service)) -> JSONResponse:
        status, body = analytics.readiness()
        return JSONResponse(status_code=status, content=body)

    @router.get("/analytics/campaigns/compare")
    def compare_campaigns(
        ids: str = Query(default=""),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        analytics: AnalyticsService = Depends(get_analytics_service),
    ) -> dict[str, Any]:
        id_list = [item.strip() for item in ids.split(",") if item.strip()]
        return {"data": analytics.compare_campaigns(id_list)}

    @router.get("/analytics/campaigns/{campaign_id}")
    def campaign_metrics(
        campaign_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        analytics: AnalyticsService = Depends(get_analytics_service),
    ) -> dict[str, Any]:
        return analytics.campaign_metrics(campaign_id)

    @router.get("/analytics/campaigns/{campaign_id}/ab")
    def campaign_ab(
        campaign_id: str,
        metric: str = Query(default="click"),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        analytics: AnalyticsService = Depends(get_analytics_service),
    ) -> dict[str, Any]:
        return analytics.ab_winner(campaign_id, metric=metric)

    @router.get("/analytics/campaigns/{campaign_id}/timeseries")
    def campaign_timeseries(
        campaign_id: str,
        interval: str = Query(default="hour"),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        analytics: AnalyticsService = Depends(get_analytics_service),
    ) -> dict[str, Any]:
        return analytics.timeseries(campaign_id, interval=interval)

    @router.get("/analytics/customers/{customer_id}/engagement")
    def customer_engagement(
        customer_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        analytics: AnalyticsService = Depends(get_analytics_service),
    ) -> dict[str, Any]:
        return analytics.customer_engagement(customer_id)

    @router.post("/analytics/reports", status_code=202)
    def create_report(
        payload: ReportCreateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        analytics: AnalyticsService = Depends(get_analytics_service),
    ) -> dict[str, Any]:
        return analytics.request_report(payload.model_dump(), actor_id=user["id"])

    @router.get("/analytics/reports")
    def list_reports(
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        analytics: AnalyticsService = Depends(get_analytics_service),
    ) -> dict[str, Any]:
        return {"data": analytics.list_reports()}

    @router.get("/analytics/reports/{report_id}")
    def get_report(
        report_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        analytics: AnalyticsService = Depends(get_analytics_service),
    ) -> dict[str, Any]:
        return analytics.get_report(report_id)

    @router.get("/analytics/reports/{report_id}/download")
    def download_report(
        report_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        analytics: AnalyticsService = Depends(get_analytics_service),
    ) -> Response:
        raw = analytics.download_report(report_id)
        return Response(
            content=raw,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="report-{report_id}.json"'},
        )

    return router
