"""Import job tracking SQL."""

from __future__ import annotations

import sqlite3
from typing import Any


def import_job_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "status": row["status"],
        "total_rows": row["total_rows"],
        "ok_rows": row["ok_rows"],
        "error_rows": row["error_rows"],
        "has_error_file": bool(row["error_file"]) and row["error_rows"] > 0,
        "error_message": row["error_message"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "completed_at": row["completed_at"],
    }


class JobRepository:
    def insert_import_job(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO import_jobs (
                id, status, total_rows, ok_rows, error_rows, source_file, error_file, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["status"],
                row.get("total_rows", 0),
                row.get("ok_rows", 0),
                row.get("error_rows", 0),
                row["source_file"],
                row.get("error_file"),
                row.get("created_by"),
                row["created_at"],
                row["updated_at"],
            ),
        )

    def get_import_job(self, conn: sqlite3.Connection, job_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM import_jobs WHERE id = ?", (job_id,)).fetchone()

    def list_import_jobs(self, conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
        return list(conn.execute("SELECT * FROM import_jobs ORDER BY created_at DESC LIMIT ?", (limit,)))

    def update_import_progress(
        self,
        conn: sqlite3.Connection,
        job_id: str,
        *,
        status: str,
        total_rows: int,
        ok_rows: int,
        error_rows: int,
        updated_at: str,
        error_file: str | None = None,
        error_message: str | None = None,
        completed_at: str | None = None,
    ) -> None:
        conn.execute(
            """
            UPDATE import_jobs
            SET status = ?, total_rows = ?, ok_rows = ?, error_rows = ?,
                error_file = COALESCE(?, error_file),
                error_message = COALESCE(?, error_message),
                updated_at = ?, completed_at = COALESCE(?, completed_at)
            WHERE id = ?
            """,
            (
                status,
                total_rows,
                ok_rows,
                error_rows,
                error_file,
                error_message,
                updated_at,
                completed_at,
                job_id,
            ),
        )

    def existing_emails_in(self, conn: sqlite3.Connection, emails: list[str]) -> set[str]:
        if not emails:
            return set()
        found: set[str] = set()
        # SQLite parameter limit safety: chunk IN queries by 400
        for idx in range(0, len(emails), 400):
            slice_emails = emails[idx : idx + 400]
            placeholders = ",".join("?" for _ in slice_emails)
            rows = conn.execute(
                f"SELECT email FROM customers WHERE deleted_at IS NULL AND email IN ({placeholders})",
                slice_emails,
            )
            for row in rows:
                found.add(str(row["email"]))
        return found
