"""Bulk CSV import job FastAPI routes."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.api.deps import ALL_ROLES, WRITER_ROLES, get_jobs_service, require_role
from app.core.errors import APIError
from app.services.jobs import JobService


def build_job_router() -> APIRouter:
    router = APIRouter(tags=["jobs"])

    @router.post("/customers/import", status_code=202, tags=["customers"])
    async def start_import(
        request: Request,
        user: dict[str, Any] = Depends(require_role(*WRITER_ROLES)),
        jobs: JobService = Depends(get_jobs_service),
    ) -> dict[str, Any]:
        raw_bytes = await request.body()
        content_type = request.headers.get("content-type", "").lower()
        if "application/json" in content_type:
            try:
                data = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise APIError(400, "bad_request", "Request body is not valid JSON") from exc
            if not isinstance(data, dict) or not isinstance(data.get("csv"), str):
                raise APIError(422, "validation_error", "csv field must be a string")
            csv_bytes = data["csv"].encode("utf-8")
        else:
            csv_bytes = raw_bytes
        return jobs.start_csv_import(csv_bytes, actor_id=user["id"])

    @router.get("/jobs/imports")
    def list_imports(
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        jobs: JobService = Depends(get_jobs_service),
    ) -> dict[str, Any]:
        return {"data": jobs.list_import_jobs()}

    @router.get("/jobs/imports/{job_id}")
    def get_import(
        job_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        jobs: JobService = Depends(get_jobs_service),
    ) -> dict[str, Any]:
        return jobs.get_import_job(job_id)

    @router.get("/jobs/imports/{job_id}/errors")
    def download_errors(
        job_id: str,
        _user: dict[str, Any] = Depends(require_role(*ALL_ROLES)),
        jobs: JobService = Depends(get_jobs_service),
    ) -> Response:
        raw = jobs.read_error_report(job_id)
        return Response(
            content=raw,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="import-{job_id}-errors.csv"'},
        )

    return router
