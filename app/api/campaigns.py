"""Campaign CRUD, launch, pause, resume, cancel, clone, and snapshot audience routes."""

from __future__ import annotations

from app.api.auth import ALL_ROLES, WRITER_ROLES
from app.core.errors import APIError
from app.core.http import Request, Response, Router
from app.services.campaigns import CampaignService


def register_campaign_routes(router: Router, campaigns: CampaignService) -> None:
    def create_campaign(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(status=201, body=campaigns.create(request.json_body(), actor_id=actor))

    def list_campaigns(request: Request) -> Response:
        return Response(body={"data": campaigns.list_campaigns(status=request.query_one("status"))})

    def get_campaign(request: Request) -> Response:
        return Response(body=campaigns.get(request.path_params["campaign_id"]))

    def update_campaign(request: Request) -> Response:
        return Response(body=campaigns.update(request.path_params["campaign_id"], request.json_body()))

    def launch_campaign(request: Request) -> Response:
        body = request.json_body() if request.body else {}
        return Response(body=campaigns.launch(request.path_params["campaign_id"], body))

    def pause_campaign(request: Request) -> Response:
        return Response(body=campaigns.transition(request.path_params["campaign_id"], "paused"))

    def resume_campaign(request: Request) -> Response:
        return Response(body=campaigns.transition(request.path_params["campaign_id"], "running"))

    def cancel_campaign(request: Request) -> Response:
        return Response(body=campaigns.transition(request.path_params["campaign_id"], "cancelled"))

    def clone_campaign(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(status=201, body=campaigns.clone(request.path_params["campaign_id"], actor_id=actor))

    def get_audience(request: Request) -> Response:
        raw_limit = request.query_one("limit", "100") or "100"
        try:
            limit = int(raw_limit)
        except ValueError:
            raise APIError(400, "bad_request", "limit must be an integer") from None
        return Response(body={"data": campaigns.list_audience(request.path_params["campaign_id"], limit=limit)})

    router.add("POST", "/campaigns", create_campaign, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/campaigns", list_campaigns, auth=True, roles=ALL_ROLES)
    router.add("GET", "/campaigns/{campaign_id}", get_campaign, auth=True, roles=ALL_ROLES)
    router.add("PATCH", "/campaigns/{campaign_id}", update_campaign, auth=True, roles=WRITER_ROLES)
    router.add("POST", "/campaigns/{campaign_id}/launch", launch_campaign, auth=True, roles=WRITER_ROLES)
    router.add("POST", "/campaigns/{campaign_id}/pause", pause_campaign, auth=True, roles=WRITER_ROLES)
    router.add("POST", "/campaigns/{campaign_id}/resume", resume_campaign, auth=True, roles=WRITER_ROLES)
    router.add("POST", "/campaigns/{campaign_id}/cancel", cancel_campaign, auth=True, roles=WRITER_ROLES)
    router.add("POST", "/campaigns/{campaign_id}/clone", clone_campaign, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/campaigns/{campaign_id}/audience", get_audience, auth=True, roles=ALL_ROLES)
