"""Segment and streaming CSV export FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_segments_service, require_role
from app.schemas.api_models import SegmentCreateRequest, SegmentUpdateRequest
from app.services.segments import SegmentService


def build_segment_router() -> APIRouter:
    router = APIRouter(tags=["segments"])

    @router.post("/segments", status_code=201)
    def create_segment(
        payload: SegmentCreateRequest,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        segments: SegmentService = Depends(get_segments_service),
    ) -> dict[str, Any]:
        return segments.create(payload.model_dump(exclude_none=True), actor_id=user["id"])

    @router.get("/segments")
    def list_segments(
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        segments: SegmentService = Depends(get_segments_service),
    ) -> dict[str, Any]:
        return {"data": segments.list_segments()}

    @router.get("/segments/{segment_id}")
    def get_segment(
        segment_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        segments: SegmentService = Depends(get_segments_service),
    ) -> dict[str, Any]:
        return segments.get(segment_id)

    @router.patch("/segments/{segment_id}")
    def update_segment(
        segment_id: str,
        payload: SegmentUpdateRequest,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        segments: SegmentService = Depends(get_segments_service),
    ) -> dict[str, Any]:
        return segments.update(segment_id, payload.model_dump(exclude_unset=True))

    @router.delete("/segments/{segment_id}")
    def delete_segment(
        segment_id: str,
        _user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        segments: SegmentService = Depends(get_segments_service),
    ) -> dict[str, Any]:
        return segments.delete(segment_id)

    @router.get("/segments/{segment_id}/members")
    def list_members(
        segment_id: str,
        limit: int = Query(default=50),
        cursor: str | None = Query(default=None),
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        segments: SegmentService = Depends(get_segments_service),
    ) -> dict[str, Any]:
        return segments.list_members(segment_id, limit=limit, cursor=cursor)

    @router.get("/segments/{segment_id}/export")
    def export_segment(
        segment_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        segments: SegmentService = Depends(get_segments_service),
    ) -> StreamingResponse:
        segments.get(segment_id)
        return StreamingResponse(
            segments.iter_export_csv(segment_id),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="segment-{segment_id}.csv"'},
        )

    @router.get("/customers/export", tags=["customers"])
    def export_all_customers(
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        segments: SegmentService = Depends(get_segments_service),
    ) -> StreamingResponse:
        return StreamingResponse(
            segments.iter_export_csv(None),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="customers.csv"'},
        )

    return router
