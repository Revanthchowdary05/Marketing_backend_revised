"""Build the FastAPI application from settings."""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.analytics import build_analytics_router
from app.api.auth import build_auth_router
from app.api.automation import build_automation_router
from app.api.campaigns import build_campaign_router
from app.api.customers import build_customer_router
from app.api.jobs import build_job_router
from app.api.messages import build_message_router
from app.api.segments import build_segment_router
from app.api.tasks import build_task_router
from app.api.templates import build_template_router
from app.api.webhooks import build_webhook_router
from app.core.config import Settings
from app.core.errors import APIError
from app.core.http import error_payload
from app.core.logging import get_logger, request_id_var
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

logger = get_logger("http")


def build_openapi(app: FastAPI) -> dict[str, Any]:
    return app.openapi()


def build_app(settings: Settings) -> tuple[FastAPI, Database]:
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.database_path).parent.mkdir(parents=True, exist_ok=True)
    db = Database(settings.database_path)
    migrate(db, settings.root_dir)

    app = FastAPI(
        title="Marketing Operations API",
        version="1.0.0",
        description="API-only marketing operations backend with FastAPI and Swagger UI.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        swagger_ui_parameters={"persistAuthorization": True},
    )
    app.state.settings = settings
    app.state.db = db
    app.state.auth_service = AuthService(db, settings)
    app.state.customers_service = CustomerService(db)
    app.state.segments_service = SegmentService(db)
    app.state.templates_service = TemplateService(db, app.state.customers_service)
    app.state.jobs_service = JobService(db, settings)
    app.state.campaigns_service = CampaignService(db)
    app.state.messages_service = MessageService(db)
    app.state.tasks_service = TaskService(db)
    app.state.automation_service = AutomationService(db)
    app.state.webhooks_service = WebhookService(db, settings)
    app.state.analytics_service = AnalyticsService(db, settings)

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next: Any) -> Any:
        request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-Id"] = request_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "http method=%s path=%s status=%s duration_ms=%s",
                request.method,
                request.url.path,
                status_code,
                duration_ms,
            )
            request_id_var.reset(token)

    def _req_id(request: Request) -> str:
        return getattr(request.state, "request_id", request_id_var.get() or "-")

    @app.exception_handler(APIError)
    async def api_error_handler(request: Request, exc: APIError) -> JSONResponse:
        req_id = _req_id(request)
        return JSONResponse(
            status_code=exc.status,
            content=error_payload(exc.code, exc.message, req_id, exc.details),
            headers={"X-Request-Id": req_id},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        req_id = _req_id(request)
        errors = exc.errors()
        if any(err.get("type") == "json_invalid" for err in errors):
            return JSONResponse(
                status_code=400,
                content=error_payload("bad_request", "Request body is not valid JSON", req_id),
                headers={"X-Request-Id": req_id},
            )
        details = [
            {
                "field": ".".join(str(part) for part in err.get("loc", []) if part != "body") or "body",
                "message": str(err.get("msg", "Invalid value")),
            }
            for err in errors
        ]
        return JSONResponse(
            status_code=422,
            content=error_payload("validation_error", "Request validation failed", req_id, details),
            headers={"X-Request-Id": req_id},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        req_id = _req_id(request)
        code = "not_found" if exc.status_code == 404 else "http_error"
        message = "Route not found" if exc.status_code == 404 else str(exc.detail)
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code, message, req_id),
            headers={"X-Request-Id": req_id},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error: %s", exc)
        req_id = _req_id(request)
        return JSONResponse(
            status_code=500,
            content=error_payload("internal_error", "Something went wrong", req_id),
            headers={"X-Request-Id": req_id},
        )

    @app.get("/health", tags=["system"])
    def health() -> JSONResponse:
        try:
            with db.connection() as conn:
                conn.execute("SELECT 1").fetchone()
        except Exception:
            return JSONResponse(status_code=503, content={"status": "down", "database": "error"})
        return JSONResponse(status_code=200, content={"status": "ok", "database": "ok"})

    app.include_router(build_auth_router(settings))
    # Register static /customers/export and /customers/import before /customers/{customer_id}.
    app.include_router(build_segment_router())
    app.include_router(build_job_router())
    app.include_router(build_template_router())
    app.include_router(build_campaign_router())
    app.include_router(build_message_router())
    app.include_router(build_task_router())
    app.include_router(build_automation_router())
    app.include_router(build_webhook_router())
    app.include_router(build_analytics_router())
    app.include_router(build_customer_router())

    return app, db
