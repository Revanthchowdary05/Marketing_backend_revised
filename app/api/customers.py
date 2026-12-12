"""HTTP adapters. They parse the request, call a service, and shape the response."""

from __future__ import annotations

from app.core.http import Request, Response, Router
from app.services.customers import CustomerService


def _limit(request: Request) -> int:
    raw = request.query_one("limit", "50")
    try:
        return int(raw or "50")
    except ValueError:
        from app.core.errors import APIError

        raise APIError(400, "bad_request", "limit must be an integer") from None


def register_customer_routes(router: Router, customers: CustomerService, *, auth: bool = False) -> None:
    def create_customer(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(status=201, body=customers.create(request.json_body(), actor))

    def list_customers(request: Request) -> Response:
        return Response(
            body=customers.list_customers(
                limit=_limit(request),
                sort=request.query_one("sort", "created_at") or "created_at",
                direction=request.query_one("direction", "desc") or "desc",
                cursor=request.query_one("cursor"),
                email=request.query_one("email"),
                q=request.query_one("q"),
                tag=request.query_one("tag"),
                created_after=request.query_one("created_after"),
                created_before=request.query_one("created_before"),
                consent_channel=request.query_one("consent_channel"),
                consent_status=request.query_one("consent_status"),
            )
        )

    def get_customer(request: Request) -> Response:
        return Response(body=customers.get(request.path_params["customer_id"]))

    def update_customer(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(body=customers.update(request.path_params["customer_id"], request.json_body(), actor))

    def delete_customer(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(body=customers.delete(request.path_params["customer_id"], actor))

    def add_tag(request: Request) -> Response:
        return Response(body=customers.add_tag(request.path_params["customer_id"], request.json_body()))

    def remove_tag(request: Request) -> Response:
        return Response(body=customers.remove_tag(request.path_params["customer_id"], request.path_params["name"]))

    def set_consent(request: Request) -> Response:
        return Response(
            body=customers.set_consent(
                request.path_params["customer_id"],
                request.path_params["channel"],
                request.json_body(),
            )
        )

    reader = ("admin", "manager", "marketer", "viewer") if auth else None
    writer = ("admin", "manager", "marketer") if auth else None
    router.add("POST", "/customers", create_customer, auth=auth, roles=writer)
    router.add("GET", "/customers", list_customers, auth=auth, roles=reader)
    router.add("GET", "/customers/{customer_id}", get_customer, auth=auth, roles=reader)
    router.add("PATCH", "/customers/{customer_id}", update_customer, auth=auth, roles=writer)
    router.add("DELETE", "/customers/{customer_id}", delete_customer, auth=auth, roles=writer)
    router.add("POST", "/customers/{customer_id}/tags", add_tag, auth=auth, roles=writer)
    router.add("DELETE", "/customers/{customer_id}/tags/{name}", remove_tag, auth=auth, roles=writer)
    router.add("PUT", "/customers/{customer_id}/consents/{channel}", set_consent, auth=auth, roles=writer)
