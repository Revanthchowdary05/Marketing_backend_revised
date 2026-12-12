"""Segment rules, live SQL evaluation, and streaming export."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from typing import Any, Iterator

from app.core.clock import utcnow_text
from app.core.errors import APIError, ValidationError
from app.core.ids import encode_cursor, new_id
from app.db.connection import Database
from app.repositories.customers import CustomerRepository, customer_dict
from app.repositories.segments import SegmentRepository, segment_dict
from app.schemas.validators import optional_str, require_str
from app.segments.compiler import compile_segment_rules

repo = SegmentRepository()
customer_repo = CustomerRepository()


class SegmentService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        name = require_str(data, "name", max_len=120)
        description = optional_str(data, "description", max_len=500) or ""
        rules = data.get("rules")
        where_sql, params = compile_segment_rules(rules)
        now = utcnow_text()
        segment_id = new_id()
        try:
            with self.db.transaction() as conn:
                repo.insert(
                    conn,
                    {
                        "id": segment_id,
                        "name": name,
                        "description": description,
                        "rules": rules,
                        "created_by": actor_id,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                count = repo.count_members(conn, where_sql, params)
                row = repo.get(conn, segment_id)
        except sqlite3.IntegrityError as exc:
            raise APIError(409, "conflict", "A segment with this name already exists") from exc
        assert row is not None
        return segment_dict(row, member_count=count)

    def list_segments(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            rows = repo.list_all(conn)
            result: list[dict[str, Any]] = []
            for row in rows:
                where_sql, params = compile_segment_rules(json.loads(row["rules"]))
                count = repo.count_members(conn, where_sql, params)
                result.append(segment_dict(row, member_count=count))
            return result

    def get(self, segment_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get(conn, segment_id)
            if row is None:
                raise APIError(404, "not_found", "Segment not found")
            where_sql, params = compile_segment_rules(json.loads(row["rules"]))
            count = repo.count_members(conn, where_sql, params)
            return segment_dict(row, member_count=count)

    def update(self, segment_id: str, data: dict[str, Any]) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        if "name" in data:
            fields["name"] = require_str(data, "name", max_len=120)
        if "description" in data:
            fields["description"] = optional_str(data, "description", max_len=500) or ""
        if "rules" in data:
            compile_segment_rules(data["rules"])
            fields["rules"] = data["rules"]
        if not fields:
            raise APIError(400, "bad_request", "No fields to update")
        fields["updated_at"] = utcnow_text()
        try:
            with self.db.transaction() as conn:
                if repo.update(conn, segment_id, fields) == 0:
                    raise APIError(404, "not_found", "Segment not found")
        except sqlite3.IntegrityError as exc:
            raise APIError(409, "conflict", "A segment with this name already exists") from exc
        return self.get(segment_id)

    def delete(self, segment_id: str) -> dict[str, Any]:
        try:
            with self.db.transaction() as conn:
                if repo.delete(conn, segment_id) == 0:
                    raise APIError(404, "not_found", "Segment not found")
        except sqlite3.IntegrityError as exc:
            raise APIError(409, "conflict", "Segment is referenced by an existing campaign") from exc
        return {"id": segment_id, "deleted": True}

    def list_members(self, segment_id: str, *, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        if limit < 1 or limit > 100:
            raise APIError(400, "bad_request", "limit must be between 1 and 100")
        with self.db.connection() as conn:
            row = repo.get(conn, segment_id)
            if row is None:
                raise APIError(404, "not_found", "Segment not found")
            where_sql, params = compile_segment_rules(json.loads(row["rules"]))
            rows = repo.list_members(conn, where_sql, params, limit=limit, cursor=cursor)
            page = rows[:limit]
            ids = [item["id"] for item in page]
            tags = customer_repo.tags_for(conn, ids)
            consents = customer_repo.consents_for(conn, ids)
            hydrated = [
                customer_dict(item, tags.get(item["id"], []), consents.get(item["id"], []))
                for item in page
            ]
        next_cursor = None
        if len(rows) > limit and page:
            last = page[-1]
            next_cursor = encode_cursor(str(last["created_at"]), str(last["id"]))
        return {"data": hydrated, "next_cursor": next_cursor, "limit": limit}

    def iter_export_csv(self, segment_id: str | None = None) -> Iterator[bytes]:
        with self.db.connection() as conn:
            where_sql: str | None = None
            params: list[Any] = []
            if segment_id is not None:
                row = repo.get(conn, segment_id)
                if row is None:
                    raise APIError(404, "not_found", "Segment not found")
                where_sql, params = compile_segment_rules(json.loads(row["rules"]))
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["id", "email", "first_name", "last_name", "phone", "attributes", "created_at"])
            yield buf.getvalue().encode("utf-8")
            for chunk in repo.iter_member_chunks(conn, where_sql, params, chunk_size=500):
                buf.seek(0)
                buf.truncate(0)
                for item in chunk:
                    writer.writerow(
                        [
                            item["id"],
                            item["email"],
                            item["first_name"],
                            item["last_name"],
                            item["phone"] or "",
                            item["attributes"],
                            item["created_at"],
                        ]
                    )
                yield buf.getvalue().encode("utf-8")
