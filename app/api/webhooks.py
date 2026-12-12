"""Signed webhook receiver and simulator HTTP routes."""

from __future__ import annotations

import json

from app.api.auth import ALL_ROLES, WRITER_ROLES
from app.core.config import Settings
from app.core.http import Request, Response, Router
from app.providers.webhook_simulator import build_signed_webhook_event
from app.schemas.validators import optional_str, require_choice, require_str
from app.services.webhooks import WEBHOOK_TYPES, WebhookService


def register_webhook_routes(router: Router, webhooks: WebhookService, settings: Settings) -> None:
    def receive_event(request: Request) -> Response:
        signature = request.headers.get("x-webhook-signature", "")
        return Response(body=webhooks.receive(request.body, signature, request.json_body()))

    def simulate_event(request: Request) -> Response:
        data = request.json_body()
        message_id = require_str(data, "message_id", max_len=64)
        event_type = require_choice(data, "type", WEBHOOK_TYPES)
        event_id = optional_str(data, "event_id", max_len=120)
        raw_body, headers = build_signed_webhook_event(
            settings.webhook_secret,
            message_id=message_id,
            event_type=event_type,
            event_id=event_id,
        )
        return Response(
            body=webhooks.receive(raw_body, headers["X-Webhook-Signature"], json.loads(raw_body.decode("utf-8")))
        )

    def list_message_events(request: Request) -> Response:
        return Response(body={"data": webhooks.list_message_events(request.path_params["message_id"])})

    router.add("POST", "/webhooks/events", receive_event, auth=False)
    router.add("POST", "/webhooks/simulate", simulate_event, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/messages/{message_id}/events", list_message_events, auth=True, roles=ALL_ROLES)
