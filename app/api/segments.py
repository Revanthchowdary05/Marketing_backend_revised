"""Segment and segment-export HTTP routes."""

from __future__ import annotations

from typing import Any

from app.api.auth import ALL_ROLES, WRITER_ROLES
from app.core.errors import APIError
from app.core.http import Request, Response, Router, write_chunk
from app.services.segments import SegmentService


def _limit(request: Request) -> int:
    raw = request.query_one("limit", "50") or "50"
    try:
        return int(raw)
    except ValueError:
        raise APIError(400, "bad_request", "limit must be an integer") from None


def register_segment_routes(router: Router, segments: SegmentService) -> None:
    def create_segment(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        return Response(status=201, body=segments.create(request.json_body(), actor_id=actor))

    def list_segments(_request: Request) -> Response:
        return Response(body={"data": segments.list_segments()})

    def get_segment(request: Request) -> Response:
        return Response(body=segments.get(request.path_params["segment_id"]))

    def update_segment(request: Request) -> Response:
        return Response(body=segments.update(request.path_params["segment_id"], request.json_body()))

    def delete_segment(request: Request) -> Response:
        return Response(body=segments.delete(request.path_params["segment_id"]))

    def list_members(request: Request) -> Response:
        return Response(
            body=segments.list_members(
                request.path_params["segment_id"],
                limit=_limit(request),
                cursor=request.query_one("cursor"),
            )
        )

    def export_segment(request: Request) -> Response:
        segment_id = request.path_params["segment_id"]
        segments.get(segment_id)

        def _stream(handler: Any) -> None:
            for chunk in segments.iter_export_csv(segment_id):
                write_chunk(handler, chunk)

        return Response(
            status=200,
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="segment-{segment_id}.csv"'},
            stream=_stream,
        )

    def export_all_customers(_request: Request) -> Response:
        def _stream(handler: Any) -> None:
            for chunk in segments.iter_export_csv(None):
                write_chunk(handler, chunk)

        return Response(
            status=200,
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="customers.csv"'},
            stream=_stream,
        )

    router.add("POST", "/segments", create_segment, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/segments", list_segments, auth=True, roles=ALL_ROLES)
    router.add("GET", "/segments/{segment_id}", get_segment, auth=True, roles=ALL_ROLES)
    router.add("PATCH", "/segments/{segment_id}", update_segment, auth=True, roles=WRITER_ROLES)
    router.add("DELETE", "/segments/{segment_id}", delete_segment, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/segments/{segment_id}/members", list_members, auth=True, roles=ALL_ROLES)
    router.add("GET", "/segments/{segment_id}/export", export_segment, auth=True, roles=ALL_ROLES)
    router.add("GET", "/customers/export", export_all_customers, auth=True, roles=ALL_ROLES)
