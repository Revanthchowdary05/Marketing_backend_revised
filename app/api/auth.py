"""Auth, user management, API keys, and audit log routes."""

from __future__ import annotations

from app.core.config import Settings
from app.core.errors import APIError
from app.core.http import Request, Response, Router
from app.core.ratelimit import TokenBucketLimiter
from app.services.auth import AuthService

ALL_ROLES = ("admin", "manager", "marketer", "viewer")
WRITER_ROLES = ("admin", "manager", "marketer")
MANAGER_ROLES = ("admin", "manager")
ADMIN_ROLES = ("admin",)


def register_auth_routes(router: Router, auth_service: AuthService, settings: Settings) -> None:
    limiter = TokenBucketLimiter(
        rate_per_second=max(settings.login_rate_per_minute / 60.0, 0.01),
        capacity=float(max(settings.login_rate_per_minute, 1)),
    )

    def register(request: Request) -> Response:
        limiter.check(f"register:{request.client_ip}")
        actor = auth_service.authenticate_headers(request.headers)
        return Response(status=201, body=auth_service.register(request.json_body(), actor=actor))

    def login(request: Request) -> Response:
        limiter.check(f"login:{request.client_ip}")
        return Response(body=auth_service.login(request.json_body()))

    def refresh(request: Request) -> Response:
        return Response(body=auth_service.refresh(request.json_body()))

    def logout(request: Request) -> Response:
        return Response(body=auth_service.logout(request.json_body()))

    def me(request: Request) -> Response:
        assert request.user is not None
        return Response(body=request.user)

    def create_user(request: Request) -> Response:
        return Response(status=201, body=auth_service.create_user(request.json_body()))

    def list_users(_request: Request) -> Response:
        return Response(body={"data": auth_service.list_users()})

    def update_user_role(request: Request) -> Response:
        return Response(body=auth_service.update_user_role(request.path_params["user_id"], request.json_body()))

    def create_api_key(request: Request) -> Response:
        assert request.user is not None
        return Response(status=201, body=auth_service.create_api_key(request.user["id"], request.json_body()))

    def list_api_keys(request: Request) -> Response:
        assert request.user is not None
        return Response(body={"data": auth_service.list_api_keys(request.user["id"])})

    def revoke_api_key(request: Request) -> Response:
        assert request.user is not None
        return Response(body=auth_service.revoke_api_key(request.path_params["key_id"], request.user))

    def list_audit_logs(request: Request) -> Response:
        raw_limit = request.query_one("limit", "50") or "50"
        try:
            limit = int(raw_limit)
        except ValueError:
            raise APIError(400, "bad_request", "limit must be an integer") from None
        return Response(
            body={
                "data": auth_service.list_audit_logs(
                    limit=limit,
                    target_type=request.query_one("target_type"),
                    target_id=request.query_one("target_id"),
                )
            }
        )

    router.add("POST", "/auth/register", register, auth=False)
    router.add("POST", "/auth/login", login, auth=False)
    router.add("POST", "/auth/refresh", refresh, auth=False)
    router.add("POST", "/auth/logout", logout, auth=False)
    router.add("GET", "/auth/me", me, auth=True, roles=ALL_ROLES)
    router.add("POST", "/users", create_user, auth=True, roles=ADMIN_ROLES)
    router.add("GET", "/users", list_users, auth=True, roles=MANAGER_ROLES)
    router.add("PATCH", "/users/{user_id}/role", update_user_role, auth=True, roles=ADMIN_ROLES)
    router.add("POST", "/api-keys", create_api_key, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/api-keys", list_api_keys, auth=True, roles=WRITER_ROLES)
    router.add("DELETE", "/api-keys/{key_id}", revoke_api_key, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/audit-logs", list_audit_logs, auth=True, roles=MANAGER_ROLES)
