"""Bulk CSV import job HTTP routes."""

from __future__ import annotations

from app.api.auth import ALL_ROLES, WRITER_ROLES
from app.core.errors import APIError
from app.core.http import Request, Response, Router
from app.services.jobs import JobService


def register_job_routes(router: Router, jobs: JobService) -> None:
    def start_import(request: Request) -> Response:
        actor = request.user["id"] if request.user else None
        content_type = request.headers.get("content-type", "").lower()
        if "application/json" in content_type:
            data = request.json_body()
            raw_csv = data.get("csv")
            if not isinstance(raw_csv, str):
                raise APIError(422, "validation_error", "csv field must be a string")
            csv_bytes = raw_csv.encode("utf-8")
        else:
            csv_bytes = request.body
        return Response(status=202, body=jobs.start_csv_import(csv_bytes, actor_id=actor))

    def list_imports(_request: Request) -> Response:
        return Response(body={"data": jobs.list_import_jobs()})

    def get_import(request: Request) -> Response:
        return Response(body=jobs.get_import_job(request.path_params["job_id"]))

    def download_errors(request: Request) -> Response:
        job_id = request.path_params["job_id"]
        raw = jobs.read_error_report(job_id)
        return Response(
            status=200,
            raw=raw,
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="import-{job_id}-errors.csv"'},
        )

    router.add("POST", "/customers/import", start_import, auth=True, roles=WRITER_ROLES)
    router.add("GET", "/jobs/imports", list_imports, auth=True, roles=ALL_ROLES)
    router.add("GET", "/jobs/imports/{job_id}", get_import, auth=True, roles=ALL_ROLES)
    router.add("GET", "/jobs/imports/{job_id}/errors", download_errors, auth=True, roles=ALL_ROLES)
