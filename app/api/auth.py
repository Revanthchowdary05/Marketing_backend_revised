"""Auth, user management, API keys, and audit log FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import (
    ADMIN_ROLES,
    ALL_ROLES,
    MANAGER_ROLES,
    WRITER_ROLES,
    get_auth_service,
    get_optional_user,
    require_role,
)
from app.core.config import Settings
from app.core.ratelimit import TokenBucketLimiter
from app.schemas.api_models import (
    ApiKeyCreateRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    RoleUpdateRequest,
)
from app.services.auth import AuthService


def build_auth_router(settings: Settings) -> APIRouter:
    router = APIRouter(tags=["auth"])
    limiter = TokenBucketLimiter(
        rate_per_second=max(settings.login_rate_per_minute / 60.0, 0.01),
        capacity=float(max(settings.login_rate_per_minute, 1)),
    )

    @router.post("/auth/register", status_code=201)
    def register(
        request: Request,
        payload: RegisterRequest,
        actor: dict[str, Any] | None = Depends(get_optional_user),
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        ip = request.client.host if request.client else "127.0.0.1"
        limiter.check(f"register:{ip}")
        return auth_service.register(payload.model_dump(exclude_none=True), actor=actor)

    @router.post("/auth/login")
    def login(
        request: Request,
        payload: LoginRequest,
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        ip = request.client.host if request.client else "127.0.0.1"
        limiter.check(f"login:{ip}")
        return auth_service.login(payload.model_dump())

    @router.post("/auth/refresh")
    def refresh(
        payload: RefreshRequest,
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        return auth_service.refresh(payload.model_dump())

    @router.post("/auth/logout")
    def logout(
        payload: RefreshRequest,
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        return auth_service.logout(payload.model_dump())

    @router.get("/auth/me")
    def me(user: dict[str, Any] = Depends(require_role(*ALL_ROLES))) -> dict[str, Any]:
        return user

    @router.post("/users", status_code=201, tags=["users"])
    def create_user(
        payload: RegisterRequest,
        _user: dict[str, Any] = Depends(require_role(*ADMIN_ROLES)),
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        return auth_service.create_user(payload.model_dump(exclude_none=True))

    @router.get("/users", tags=["users"])
    def list_users(
        _user: dict[str, Any] = Depends(require_role(*MANAGER_ROLES)),
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        return {"data": auth_service.list_users()}

    @router.patch("/users/{user_id}/role", tags=["users"])
    def update_user_role(
        user_id: str,
        payload: RoleUpdateRequest,
        _user: dict[str, Any] = Depends(require_role(*ADMIN_ROLES)),
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        return auth_service.update_user_role(user_id, payload.model_dump())

    @router.post("/api-keys", status_code=201, tags=["api-keys"])
    def create_api_key(
        payload: ApiKeyCreateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        return auth_service.create_api_key(user["id"], payload.model_dump())

    @router.get("/api-keys", tags=["api-keys"])
    def list_api_keys(
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        return {"data": auth_service.list_api_keys(user["id"])}

    @router.delete("/api-keys/{key_id}", tags=["api-keys"])
    def revoke_api_key(
        key_id: str,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        return auth_service.revoke_api_key(key_id, user)

    @router.get("/audit-logs", tags=["audit-logs"])
    def list_audit_logs(
        limit: int = Query(default=50),
        target_type: str | None = Query(default=None),
        target_id: str | None = Query(default=None),
        _user: dict[str, Any] = Depends(require_role(*MANAGER_ROLES)),
        auth_service: AuthService = Depends(get_auth_service),
    ) -> dict[str, Any]:
        return {
            "data": auth_service.list_audit_logs(
                limit=limit,
                target_type=target_type,
                target_id=target_id,
            )
        }

    return router
