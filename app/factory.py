"""Build the HTTP application from settings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.api.analytics import register_analytics_routes
from app.api.auth import register_auth_routes
from app.api.automation import register_automation_routes
from app.api.campaigns import register_campaign_routes
from app.api.customers import register_customer_routes
from app.api.jobs import register_job_routes
from app.api.messages import register_message_routes
from app.api.segments import register_segment_routes
from app.api.tasks import register_task_routes
from app.api.templates import register_template_routes
from app.api.webhooks import register_webhook_routes
from app.core.config import Settings
from app.core.http import AppServer, Request, Response, Router
from app.db.connection import Database
from app.db.migrate import migrate
from app.services.analytics import AnalyticsService
from app.services.auth import AuthService
from app.services.automation import AutomationService
from app.services.campaigns import CampaignService
from app.services.customers import CustomerService
from app.services.jobs import JobService
from app.services.messages import MessageService
from app.services.segments import SegmentService
from app.services.tasks import TaskService
from app.services.templates import TemplateService
from app.services.webhooks import WebhookService


def build_openapi(router: Router) -> dict[str, Any]:
    paths: dict[str, Any] = {}
    for route in router.routes:
        paths.setdefault(route.pattern, {})[route.method.lower()] = {
            "summary": f"{route.method} {route.pattern}",
            "responses": {"200": {"description": "OK"}},
        }
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "Marketing Operations API",
            "version": "1.0.0",
            "description": "API-only marketing operations backend.",
        },
        "paths": paths,
    }


def build_app(settings: Settings) -> tuple[AppServer, Database]:
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.database_path).parent.mkdir(parents=True, exist_ok=True)
    db = Database(settings.database_path)
    migrate(db, settings.root_dir)
    auth_service = AuthService(db, settings)
    customers = CustomerService(db)
    segments = SegmentService(db)
    templates = TemplateService(db, customers)
    jobs = JobService(db, settings)
    campaigns = CampaignService(db)
    messages = MessageService(db)
    tasks = TaskService(db)
    automation = AutomationService(db)
    webhooks = WebhookService(db, settings)
    analytics = AnalyticsService(db, settings)
    router = Router()

    def health(_request: Request) -> Response:
        try:
            with db.connection() as conn:
                conn.execute("SELECT 1").fetchone()
        except Exception:
            return Response(status=503, body={"status": "down", "database": "error"})
        return Response(body={"status": "ok", "database": "ok"})

    def openapi(_request: Request) -> Response:
        return Response(body=build_openapi(router))

    def docs(_request: Request) -> Response:
        items = "".join(f"<li><code>{route.method}</code> {route.pattern}</li>" for route in router.routes)
        html = (
            "<!doctype html><html><head><meta charset='utf-8'><title>Marketing Ops API</title></head>"
            f"<body><h1>Marketing Ops API</h1><ul>{items}</ul>"
            "<p><a href='/openapi.json'>openapi.json</a></p></body></html>"
        )
        return Response(raw=html.encode("utf-8"), content_type="text/html; charset=utf-8")

    router.add("GET", "/health", health, auth=False)
    router.add("GET", "/openapi.json", openapi, auth=False)
    router.add("GET", "/docs", docs, auth=False)
    register_auth_routes(router, auth_service, settings)
    register_segment_routes(router, segments)
    register_template_routes(router, templates)
    register_job_routes(router, jobs)
    register_campaign_routes(router, campaigns)
    register_message_routes(router, messages)
    register_task_routes(router, tasks)
    register_automation_routes(router, automation)
    register_webhook_routes(router, webhooks, settings)
    register_analytics_routes(router, analytics)
    register_customer_routes(router, customers, auth=True)

    def authenticate(request: Request) -> dict[str, Any] | None:
        return auth_service.authenticate_headers(request.headers)

    return AppServer(router, authenticate), db
