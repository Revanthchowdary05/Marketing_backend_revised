"""Message inspection, retry, and cancel FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_messages_service, require_role
from app.services.messages import MessageService


def build_message_router() -> APIRouter:
    router = APIRouter(prefix="/messages", tags=["messages"])

    @router.get("")
    def list_messages(
        campaign_id: str | None = Query(default=None),
        status: str | None = Query(default=None),
        channel: str | None = Query(default=None),
        limit: int = Query(default=50),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        messages: MessageService = Depends(get_messages_service),
    ) -> dict[str, Any]:
        return {
            "data": messages.list_messages(
                campaign_id=campaign_id,
                status=status,
                channel=channel,
                limit=limit,
            )
        }

    @router.get("/{message_id}")
    def get_message(
        message_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        messages: MessageService = Depends(get_messages_service),
    ) -> dict[str, Any]:
        return messages.get(message_id)

    @router.post("/{message_id}/retry")
    def retry_message(
        message_id: str,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        messages: MessageService = Depends(get_messages_service),
    ) -> dict[str, Any]:
        return messages.retry(message_id)

    @router.post("/{message_id}/cancel")
    def cancel_message(
        message_id: str,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        messages: MessageService = Depends(get_messages_service),
    ) -> dict[str, Any]:
        return messages.cancel(message_id)

    return router
