"""Signed webhook receiver and simulator FastAPI routes."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_settings, get_webhooks_service, require_role
from app.core.config import Settings
from app.core.errors import APIError
from app.providers.webhook_simulator import build_signed_webhook_event
from app.schemas.api_models import WebhookEventRequest, WebhookSimulateRequest
from app.services.webhooks import WebhookService


def build_webhook_router() -> APIRouter:
    router = APIRouter(tags=["webhooks"])

    @router.post("/webhooks/events")
    async def receive_event(
        request: Request,
        x_webhook_signature: str = Header(default=""),
        webhooks: WebhookService = Depends(get_webhooks_service),
    ) -> dict[str, Any]:
        raw_body = await request.body()
        try:
            parsed = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise APIError(400, "bad_request", "Request body is not valid JSON") from exc
        if not isinstance(parsed, dict):
            raise APIError(400, "bad_request", "JSON body must be an object")
        return webhooks.receive(raw_body, x_webhook_signature, parsed)

    @router.post("/webhooks/simulate")
    def simulate_event(
        payload: WebhookSimulateRequest,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        webhooks: WebhookService = Depends(get_webhooks_service),
        settings: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        raw_body, headers = build_signed_webhook_event(
            settings.webhook_secret,
            message_id=payload.message_id,
            event_type=payload.type,
            event_id=payload.event_id,
        )
        return webhooks.receive(
            raw_body,
            headers["X-Webhook-Signature"],
            json.loads(raw_body.decode("utf-8")),
        )

    @router.get("/messages/{message_id}/events", tags=["messages"])
    def list_message_events(
        message_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        webhooks: WebhookService = Depends(get_webhooks_service),
    ) -> dict[str, Any]:
        return {"data": webhooks.list_message_events(message_id)}

    return router


_ = WebhookEventRequest
