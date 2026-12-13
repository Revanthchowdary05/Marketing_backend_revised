"""Reusable FastAPI authentication and role-based access control dependencies."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from app.core.errors import APIError

bearer_scheme = HTTPBearer(auto_error=False, description="Paste JWT access_token from /auth/login")
api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False, description="System API key (mk_...)")

ALL_ROLES = ("admin", "manager", "marketer", "viewer")
WRITER_ROLES = ("admin", "manager", "marketer")
MANAGER_ROLES = ("admin", "manager")
ADMIN_ROLES = ("admin",)


def get_auth_service(request: Request) -> Any:
    return request.app.state.auth_service


def get_settings(request: Request) -> Any:
    return request.app.state.settings


def get_customers_service(request: Request) -> Any:
    return request.app.state.customers_service


def get_segments_service(request: Request) -> Any:
    return request.app.state.segments_service


def get_templates_service(request: Request) -> Any:
    return request.app.state.templates_service


def get_jobs_service(request: Request) -> Any:
    return request.app.state.jobs_service


def get_campaigns_service(request: Request) -> Any:
    return request.app.state.campaigns_service


def get_messages_service(request: Request) -> Any:
    return request.app.state.messages_service


def get_tasks_service(request: Request) -> Any:
    return request.app.state.tasks_service


def get_automation_service(request: Request) -> Any:
    return request.app.state.automation_service


def get_webhooks_service(request: Request) -> Any:
    return request.app.state.webhooks_service


def get_analytics_service(request: Request) -> Any:
    return request.app.state.analytics_service


def get_optional_user(
    request: Request,
    _bearer: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    _api_key: str | None = Security(api_key_scheme),
) -> dict[str, Any] | None:
    headers = {k.lower(): v for k, v in request.headers.items()}
    return get_auth_service(request).authenticate_headers(headers)


def get_current_user(
    user: dict[str, Any] | None = Depends(get_optional_user),
) -> dict[str, Any]:
    if user is None:
        raise APIError(401, "unauthorized", "Authentication is required")
    return user


def require_role(*roles: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def _checker(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if user["role"] not in roles:
            raise APIError(403, "forbidden", "You do not have permission to do that")
        return user

    return _checker
