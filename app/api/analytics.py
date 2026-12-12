"""Analytics, A/B testing, time-series, and async report HTTP routes."""

from __future__ import annotations

from app.api.auth import ALL_ROLES, WRITER_ROLES
from app.core.http import Request, Response, Router
from app.services.analytics import AnalyticsService


def register_analytics_routes(router: Router, analytics: AnalyticsService) -> None:
    def readiness(_request: Request) -> Response:
        status, body = analytics.readiness()
        return Response(status=status, body=body)

    def compare_campaigns(request: Request) -> Response:
        raw_ids = request.query_one("ids", "") or ""
        ids = [item.strip() for item in raw_ids.split(",") if item.strip()]
        return Response(body={"data": analytics.compare_campaigns(ids)})

    def campaign_metrics(request: Request) -> Response:
        return Response(body=analytics.campaign_metrics(request.path_params["campaign_id"]))

    def campaign_ab(request: Request) -> Response:
        metric = request.query_one("metric", "click") or "click"
        return Response(body=analytics.ab_winner(request.path_params["campaign_id"], metric=metric))

    def campaign_timeseries(request: Request) -> Response:
        interval = request.query_one("interval", "hour") or "hour"
        return Response(body=analytics.timeseries(request.path_params["campaign_id"], interval=interval))

    def customer_engagement(request: Request) -> Response:
        return Response(body=analytics.customer_engagement(request.path_params["customer_id"]))

    def create_report(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(status=202, body=analytics.request_report(request.json_body(), actor_id=actor))

    def list_reports(_request: Request) -> Response:
        return Response(body={"data": analytics.list_reports()})

    def get_report(request: Request) -> Response:
        return Response(body=analytics.get_report(request.path_params["report_id"]))

    def download_report(request: Request) -> Response:
        report_id = request.path_params["report_id"]
        raw = analytics.download_report(report_id)
        return Response(
            status=200,
            raw=raw,
            content_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="report-{report_id}.json"'},
        )

    router.add("GET", "/ready", readiness, auth=False)
    router.add("GET", "/analytics/campaigns/compare", compare_campaigns, auth=True, roles=ALL_ROLES)
    router.add("GET", "/analytics/campaigns/{campaign_id}", campaign_metrics, auth=True, roles=ALL_ROLES)
    router.add("GET", "/analytics/campaigns/{campaign_id}/ab", campaign_ab, auth=True, roles=ALL_ROLES)
    router.add("GET", "/analytics/campaigns/{campaign_id}/timeseries", campaign_timeseries, auth=True, roles=ALL_ROLES)
    router.add("GET", "/analytics/customers/{customer_id}/engagement", customer_engagement, auth=True, roles=ALL_ROLES)
    router.add("POST", "/analytics/reports", create_report, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/analytics/reports", list_reports, auth=True, roles=ALL_ROLES)
    router.add("GET", "/analytics/reports/{report_id}", get_report, auth=True, roles=ALL_ROLES)
    router.add("GET", "/analytics/reports/{report_id}/download", download_report, auth=True, roles=ALL_ROLES)
