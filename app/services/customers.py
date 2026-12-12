"""Customer rules: uniqueness, soft delete, tags, consent, keyset pages."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.core.clock import utcnow_text
from app.core.errors import APIError
from app.core.ids import encode_cursor, new_id
from app.db.connection import Database
from app.repositories.auth import AuthRepository
from app.repositories.automation import AutomationRepository
from app.repositories.customers import SORTS, CustomerRepository, customer_dict, translate_integrity
from app.schemas.models import ConsentUpdateInput, CustomerCreateInput, CustomerResponse
from app.schemas.validators import (
    CHANNELS,
    CONSENT_STATUSES,
    optional_attributes,
    optional_email,
    optional_str,
    optional_tags,
    require_email,
    require_str,
)

repo = CustomerRepository()
auth_repo = AuthRepository()
event_repo = AutomationRepository()


class CustomerService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        payload = CustomerCreateInput.validate(data)
        now = utcnow_text()
        customer_id = new_id()
        row = {
            "id": customer_id,
            "email": payload.email,
            "first_name": payload.first_name,
            "last_name": payload.last_name,
            "phone": payload.phone,
            "attributes": payload.attributes,
            "created_at": now,
            "updated_at": now,
        }
        try:
            with self.db.transaction() as conn:
                repo.insert(conn, row)
                for name in payload.tags:
                    tag_id = repo.ensure_tag(conn, name, new_id())
                    repo.add_tag(conn, customer_id, tag_id)
                self._after_write(conn, actor_id, "customer.created", customer_id)
        except sqlite3.IntegrityError as exc:
            raise translate_integrity(exc) from exc
        return self.get(customer_id)

    def get(self, customer_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get(conn, customer_id)
            if row is None:
                raise APIError(404, "not_found", "Customer not found")
            return self._hydrate(conn, [row])[0]

    def update(self, customer_id: str, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        if "email" in data:
            fields["email"] = require_email(data)
        if "first_name" in data:
            fields["first_name"] = require_str(data, "first_name", max_len=100)
        if "last_name" in data:
            fields["last_name"] = require_str(data, "last_name", max_len=100)
        if "phone" in data:
            fields["phone"] = optional_str(data, "phone", max_len=32)
        if "attributes" in data:
            fields["attributes"] = optional_attributes(data) or {}
        if not fields and "tags" not in data:
            raise APIError(400, "bad_request", "No fields to update")
        fields["updated_at"] = utcnow_text()
        tags = optional_tags(data) if "tags" in data else None
        try:
            with self.db.transaction() as conn:
                current = repo.get(conn, customer_id)
                if current is None:
                    raise APIError(404, "not_found", "Customer not found")
                repo.update(conn, customer_id, fields)
                if tags is not None:
                    conn.execute("DELETE FROM customer_tags WHERE customer_id = ?", (customer_id,))
                    for name in tags:
                        tag_id = repo.ensure_tag(conn, name, new_id())
                        repo.add_tag(conn, customer_id, tag_id)
                self._after_write(conn, actor_id, "customer.updated", customer_id)
        except sqlite3.IntegrityError as exc:
            raise translate_integrity(exc) from exc
        return self.get(customer_id)

    def delete(self, customer_id: str, actor_id: str | None = None) -> dict[str, Any]:
        with self.db.transaction() as conn:
            current = repo.get(conn, customer_id)
            if current is None:
                raise APIError(404, "not_found", "Customer not found")
            repo.soft_delete(conn, customer_id, utcnow_text())
            self._after_write(conn, actor_id, "customer.deleted", customer_id)
        return {"id": customer_id, "deleted": True}

    def list_customers(
        self,
        *,
        limit: int,
        sort: str,
        direction: str,
        cursor: str | None,
        email: str | None,
        q: str | None,
        tag: str | None,
        created_after: str | None,
        created_before: str | None,
        consent_channel: str | None,
        consent_status: str | None,
    ) -> dict[str, Any]:
        if sort not in SORTS:
            raise APIError(400, "bad_request", "sort must be created_at, email, or last_name")
        if direction not in ("asc", "desc"):
            raise APIError(400, "bad_request", "direction must be asc or desc")
        if limit < 1 or limit > 100:
            raise APIError(400, "bad_request", "limit must be between 1 and 100")
        if consent_channel and consent_channel not in CHANNELS:
            raise APIError(400, "bad_request", "consent_channel must be email, sms, or push")
        if consent_status and consent_status not in CONSENT_STATUSES:
            raise APIError(400, "bad_request", "consent_status must be opted_in or opted_out")
        if (consent_channel is None) != (consent_status is None):
            raise APIError(400, "bad_request", "consent_channel and consent_status must be sent together")
        normalized_email = optional_email({"email": email}) if email else None
        with self.db.connection() as conn:
            rows = repo.list_page(
                conn,
                limit=limit,
                sort=sort,
                direction=direction,
                cursor=cursor,
                email=normalized_email,
                q=q,
                tag=tag.lower() if tag else None,
                created_after=created_after,
                created_before=created_before,
                consent_channel=consent_channel,
                consent_status=consent_status,
            )
            page = rows[:limit]
            hydrated = self._hydrate(conn, page)
        next_cursor = None
        if len(rows) > limit and page:
            last = page[-1]
            sort_value = last[sort]
            next_cursor = encode_cursor(str(sort_value), str(last["id"]))
        return {"data": hydrated, "next_cursor": next_cursor, "limit": limit}

    def add_tag(self, customer_id: str, data: dict[str, Any]) -> dict[str, Any]:
        name = require_str(data, "name", max_len=64).lower()
        with self.db.transaction() as conn:
            if repo.get(conn, customer_id) is None:
                raise APIError(404, "not_found", "Customer not found")
            tag_id = repo.ensure_tag(conn, name, new_id())
            repo.add_tag(conn, customer_id, tag_id)
            conn.execute(
                "UPDATE customers SET updated_at = ? WHERE id = ?",
                (utcnow_text(), customer_id),
            )
        return self.get(customer_id)

    def remove_tag(self, customer_id: str, name: str) -> dict[str, Any]:
        with self.db.transaction() as conn:
            if repo.get(conn, customer_id) is None:
                raise APIError(404, "not_found", "Customer not found")
            if not repo.remove_tag(conn, customer_id, name.lower()):
                raise APIError(404, "not_found", "Tag not found on this customer")
        return self.get(customer_id)

    def set_consent(self, customer_id: str, channel: str, data: dict[str, Any]) -> dict[str, Any]:
        if channel not in CHANNELS:
            raise APIError(400, "bad_request", "channel must be email, sms, or push")
        payload = ConsentUpdateInput.validate(data)
        with self.db.transaction() as conn:
            if repo.get(conn, customer_id) is None:
                raise APIError(404, "not_found", "Customer not found")
            repo.upsert_consent(conn, new_id(), customer_id, channel, payload.status, utcnow_text())
        return self.get(customer_id)

    def _hydrate(self, conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
        ids = [row["id"] for row in rows]
        tags = repo.tags_for(conn, ids)
        consents = repo.consents_for(conn, ids)
        return [
            CustomerResponse.from_dict(
                customer_dict(row, tags.get(row["id"], []), consents.get(row["id"], []))
            ).to_dict()
            for row in rows
        ]

    def _after_write(self, conn: sqlite3.Connection, actor_id: str | None, action: str, customer_id: str) -> None:
        now = utcnow_text()
        auth_repo.insert_audit_log(
            conn,
            new_id(),
            actor_id,
            action,
            "customer",
            customer_id,
            None,
            now,
        )
        event_repo.insert_domain_event(
            conn,
            event_id=new_id(),
            event_type=action,
            aggregate_type="customer",
            aggregate_id=customer_id,
            payload={"customer_id": customer_id, "actor_id": actor_id},
            created_at=now,
        )
