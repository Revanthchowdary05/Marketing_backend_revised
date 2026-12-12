"""Template and template_versions SQL."""

from __future__ import annotations

import sqlite3
from typing import Any


def template_dict(row: sqlite3.Row, latest: sqlite3.Row | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": row["id"],
        "name": row["name"],
        "channel": row["channel"],
        "current_version": row["current_version"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if latest is not None:
        data["subject"] = latest["subject"]
        data["body"] = latest["body"]
        data["latest_version_id"] = latest["id"]
    return data


def version_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "template_id": row["template_id"],
        "version": row["version"],
        "subject": row["subject"],
        "body": row["body"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


class TemplateRepository:
    def insert_template(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO templates (id, name, channel, current_version, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["name"],
                row["channel"],
                row["current_version"],
                row["created_by"],
                row["created_at"],
                row["updated_at"],
            ),
        )

    def insert_version(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO template_versions (id, template_id, version, subject, body, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["template_id"],
                row["version"],
                row["subject"],
                row["body"],
                row["created_by"],
                row["created_at"],
            ),
        )

    def get(self, conn: sqlite3.Connection, template_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM templates WHERE id = ?", (template_id,)).fetchone()

    def list_all(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        return list(conn.execute("SELECT * FROM templates ORDER BY created_at DESC, id DESC"))

    def get_version(self, conn: sqlite3.Connection, template_id: str, version: int) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM template_versions WHERE template_id = ? AND version = ?",
            (template_id, version),
        ).fetchone()

    def get_version_by_id(self, conn: sqlite3.Connection, version_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM template_versions WHERE id = ?", (version_id,)).fetchone()

    def list_versions(self, conn: sqlite3.Connection, template_id: str) -> list[sqlite3.Row]:
        return list(
            conn.execute(
                "SELECT * FROM template_versions WHERE template_id = ? ORDER BY version DESC",
                (template_id,),
            )
        )

    def bump_version(
        self,
        conn: sqlite3.Connection,
        template_id: str,
        next_version: int,
        updated_at: str,
        name: str | None = None,
    ) -> None:
        if name is not None:
            conn.execute(
                "UPDATE templates SET name = ?, current_version = ?, updated_at = ? WHERE id = ?",
                (name, next_version, updated_at, template_id),
            )
        else:
            conn.execute(
                "UPDATE templates SET current_version = ?, updated_at = ? WHERE id = ?",
                (next_version, updated_at, template_id),
            )
