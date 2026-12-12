"""Automation sequences and domain event HTTP routes."""

from __future__ import annotations

from app.api.auth import ALL_ROLES, WRITER_ROLES
from app.core.http import Request, Response, Router
from app.schemas.validators import require_str
from app.services.automation import AutomationService


def register_automation_routes(router: Router, automation: AutomationService) -> None:
    def create_sequence(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(status=201, body=automation.create_sequence(request.json_body(), actor_id=actor))

    def list_sequences(_request: Request) -> Response:
        return Response(body={"data": automation.list_sequences()})

    def get_sequence(request: Request) -> Response:
        return Response(body=automation.get_sequence(request.path_params["sequence_id"]))

    def enroll_customer(request: Request) -> Response:
        customer_id = require_str(request.json_body(), "customer_id", max_len=64)
        return Response(status=201, body=automation.enroll(request.path_params["sequence_id"], customer_id))

    def emit_event(request: Request) -> Response:
        return Response(status=202, body=automation.emit_event(request.json_body()))

    def list_events(request: Request) -> Response:
        return Response(body={"data": automation.list_events(status=request.query_one("status"))})

    router.add("POST", "/sequences", create_sequence, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/sequences", list_sequences, auth=True, roles=ALL_ROLES)
    router.add("GET", "/sequences/{sequence_id}", get_sequence, auth=True, roles=ALL_ROLES)
    router.add("POST", "/sequences/{sequence_id}/enroll", enroll_customer, auth=True, roles=WRITER_ROLES)
    router.add("POST", "/events", emit_event, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/events", list_events, auth=True, roles=ALL_ROLES)
