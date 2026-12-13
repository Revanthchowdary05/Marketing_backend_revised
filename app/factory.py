"""Build the HTTP application from settings."""

from __future__ import annotations

import re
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


PATH_PARAM_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")

REQUEST_EXAMPLES: dict[tuple[str, str], dict[str, Any]] = {
    ("POST", "/auth/register"): {
        "email": "admin@example.com",
        "password": "StrongPassword123!",
        "full_name": "Admin User",
        "role": "admin",
    },
    ("POST", "/auth/login"): {"email": "admin@example.com", "password": "StrongPassword123!"},
    ("POST", "/auth/refresh"): {"refresh_token": "paste-refresh-token"},
    ("POST", "/customers"): {
        "email": "ada@example.com",
        "first_name": "Ada",
        "last_name": "Lovelace",
        "phone": "+15551234567",
        "attributes": {"plan": "pro"},
        "tags": ["vip"],
    },
    ("PUT", "/customers/{customer_id}/consents/{channel}"): {"status": "opted_in"},
    ("POST", "/segments"): {
        "name": "VIP Pro",
        "rules": {
            "op": "AND",
            "conditions": [
                {"field": "tag", "operator": "eq", "value": "vip"},
                {"field": "attr.plan", "operator": "eq", "value": "pro"},
            ],
        },
    },
    ("POST", "/templates"): {
        "name": "Welcome Email",
        "channel": "email",
        "subject": "Hi {{first_name}}",
        "body": "Welcome {{first_name}} ({{attr.plan}})!",
    },
    ("POST", "/campaigns"): {
        "name": "Spring Sale",
        "channel": "email",
        "budget": 500,
        "include_segment_ids": ["segment-uuid"],
        "variants": [{"name": "A", "template_id": "template-uuid", "traffic_pct": 100}],
    },
    ("POST", "/tasks"): {"title": "Review Launch Copy", "priority": "high"},
}


def _route_tag(pattern: str) -> str:
    part = pattern.strip("/").split("/", 1)[0]
    if part in ("health", "ready", "openapi.json", "docs"):
        return "system"
    return part or "system"


def build_openapi(router: Router) -> dict[str, Any]:
    paths: dict[str, Any] = {}
    for route in router.routes:
        if route.pattern in ("/openapi.json", "/docs"):
            continue
        params = [
            {
                "name": name,
                "in": "path",
                "required": True,
                "schema": {"type": "string"},
            }
            for name in PATH_PARAM_RE.findall(route.pattern)
        ]
        op: dict[str, Any] = {
            "tags": [_route_tag(route.pattern)],
            "summary": f"{route.method} {route.pattern}",
            "responses": {
                "200": {"description": "Success"},
                "400": {"description": "Bad request"},
                "401": {"description": "Unauthorized"},
                "403": {"description": "Forbidden"},
                "404": {"description": "Not found"},
                "409": {"description": "Conflict"},
                "422": {"description": "Validation error"},
            },
        }
        if params:
            op["parameters"] = params
        if route.auth:
            op["security"] = [{"BearerAuth": []}, {"ApiKeyAuth": []}]
        if route.method in ("POST", "PUT", "PATCH"):
            example = REQUEST_EXAMPLES.get((route.method, route.pattern))
            media: dict[str, Any] = {"schema": {"type": "object"}}
            if example is not None:
                media["example"] = example
            content: dict[str, Any] = {"application/json": media}
            if route.pattern == "/customers/import":
                content["text/csv"] = {"schema": {"type": "string"}}
            op["requestBody"] = {"required": False, "content": content}
        paths.setdefault(route.pattern, {})[route.method.lower()] = op
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "Marketing Operations API",
            "version": "1.0.0",
            "description": "API-only marketing operations backend with Swagger UI.",
        },
        "components": {
            "securitySchemes": {
                "BearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
                "ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "X-API-Key"},
            }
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
        fallback_items = "".join(
            f"<li><code>{route.method}</code> {route.pattern}</li>" for route in router.routes
        )
        html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Marketing Operations API — Swagger UI</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css" />
  <style>
    body {{ margin: 0; background: #fafafa; }}
    #offline-fallback {{ font-family: system-ui, sans-serif; padding: 16px 24px; display: none; }}
  </style>
</head>
<body>
  <div id="swagger-ui"></div>
  <div id="offline-fallback">
    <h1>Marketing Operations API</h1>
    <p>Swagger UI assets could not load from CDN. OpenAPI spec: <a href="/openapi.json">/openapi.json</a></p>
    <ul>{fallback_items}</ul>
  </div>
  <script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
  <script>
    if (window.SwaggerUIBundle) {{
      window.ui = SwaggerUIBundle({{
        url: "/openapi.json",
        dom_id: "#swagger-ui",
        deepLinking: true,
        persistAuthorization: true,
        presets: [SwaggerUIBundle.presets.apis]
      }});
    }} else {{
      document.getElementById("offline-fallback").style.display = "block";
    }}
  </script>
</body>
</html>"""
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
