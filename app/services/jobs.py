"""Bulk import job orchestration and error file retrieval."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from app.core.clock import utcnow_text
from app.core.config import Settings
from app.core.errors import APIError
from app.core.ids import new_id
from app.db.connection import Database
from app.repositories.jobs import JobRepository, import_job_dict
from app.workers.importer import run_import_job

repo = JobRepository()


class JobService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def start_csv_import(self, csv_bytes: bytes, actor_id: str | None = None) -> dict[str, Any]:
        if not csv_bytes.strip():
            raise APIError(400, "bad_request", "CSV payload cannot be empty")
        job_id = new_id()
        imports_dir = Path(self.settings.data_dir) / "imports"
        imports_dir.mkdir(parents=True, exist_ok=True)
        source_path = imports_dir / f"{job_id}.csv"
        error_path = imports_dir / f"{job_id}_errors.csv"
        source_path.write_bytes(csv_bytes)
        now = utcnow_text()
        with self.db.transaction() as conn:
            repo.insert_import_job(
                conn,
                {
                    "id": job_id,
                    "status": "pending",
                    "source_file": str(source_path),
                    "error_file": str(error_path),
                    "created_by": actor_id,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            row = repo.get_import_job(conn, job_id)
        assert row is not None
        thread = threading.Thread(
            target=run_import_job,
            args=(self.db, job_id, source_path, error_path),
            daemon=True,
        )
        thread.start()
        return import_job_dict(row)

    def get_import_job(self, job_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get_import_job(conn, job_id)
            if row is None:
                raise APIError(404, "not_found", "Import job not found")
            return import_job_dict(row)

    def list_import_jobs(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            return [import_job_dict(row) for row in repo.list_import_jobs(conn)]

    def read_error_report(self, job_id: str) -> bytes:
        with self.db.connection() as conn:
            row = repo.get_import_job(conn, job_id)
            if row is None:
                raise APIError(404, "not_found", "Import job not found")
            error_file = row["error_file"]
        if not error_file or not Path(error_file).exists():
            raise APIError(404, "not_found", "Error report is not available yet")
        return Path(error_file).read_bytes()
