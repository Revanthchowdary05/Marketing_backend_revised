"""Message inspection, retry, and cancel HTTP routes."""

from __future__ import annotations

from app.api.auth import ALL_ROLES, WRITER_ROLES
from app.core.errors import APIError
from app.core.http import Request, Response, Router
from app.services.messages import MessageService


def register_message_routes(router: Router, messages: MessageService) -> None:
    def list_messages(request: Request) -> Response:
        raw_limit = request.query_one("limit", "50") or "50"
        try:
            limit = int(raw_limit)
        except ValueError:
            raise APIError(400, "bad_request", "limit must be an integer") from None
        return Response(
            body={
                "data": messages.list_messages(
                    campaign_id=request.query_one("campaign_id"),
                    status=request.query_one("status"),
                    channel=request.query_one("channel"),
                    limit=limit,
                )
            }
        )

    def get_message(request: Request) -> Response:
        return Response(body=messages.get(request.path_params["message_id"]))

    def retry_message(request: Request) -> Response:
        return Response(body=messages.retry(request.path_params["message_id"]))

    def cancel_message(request: Request) -> Response:
        return Response(body=messages.cancel(request.path_params["message_id"]))

    router.add("GET", "/messages", list_messages, auth=True, roles=ALL_ROLES)
    router.add("GET", "/messages/{message_id}", get_message, auth=True, roles=ALL_ROLES)
    router.add("POST", "/messages/{message_id}/retry", retry_message, auth=True, roles=WRITER_ROLES)
    router.add("POST", "/messages/{message_id}/cancel", cancel_message, auth=True, roles=WRITER_ROLES)
