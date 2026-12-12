"""Campaign lifecycle, state machine, optimistic launch snapshots, and cloning."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.core.clock import parse_utc, utcnow, utcnow_text
from app.core.errors import APIError, ValidationError
from app.core.ids import new_id
from app.db.connection import Database
from app.repositories.campaigns import CampaignRepository, campaign_dict
from app.repositories.segments import SegmentRepository
from app.repositories.templates import TemplateRepository
from app.schemas.validators import (
    optional_int,
    optional_number,
    optional_str,
    require_channel,
    require_int,
    require_str,
)

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"scheduled", "running", "cancelled"},
    "scheduled": {"running", "paused", "cancelled"},
    "running": {"paused", "completed", "cancelled"},
    "paused": {"running", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}

repo = CampaignRepository()
seg_repo = SegmentRepository()
tpl_repo = TemplateRepository()


def _validate_transition(current: str, target: str) -> None:
    if target not in ALLOWED_TRANSITIONS.get(current, set()):
        raise APIError(409, "conflict", f"Cannot transition campaign from '{current}' to '{target}'")


def _parse_scheduled_at(raw: str | None) -> str | None:
    if raw is None:
        return None
    try:
        dt = parse_utc(raw)
    except ValueError as exc:
        raise ValidationError("scheduled_at must be a valid ISO-8601 UTC timestamp", "scheduled_at") from exc
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class CampaignService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _resolve_segments(
        self,
        conn: sqlite3.Connection,
        include_ids: Any,
        exclude_ids: Any,
    ) -> list[tuple[str, bool]]:
        if not isinstance(include_ids, list) or not include_ids:
            raise ValidationError("include_segment_ids must be a non-empty list", "include_segment_ids")
        exc_list = exclude_ids if exclude_ids is not None else []
        if not isinstance(exc_list, list):
            raise ValidationError("exclude_segment_ids must be a list", "exclude_segment_ids")
        seen: dict[str, bool] = {}
        for sid in include_ids:
            if not isinstance(sid, str) or seg_repo.get(conn, sid) is None:
                raise ValidationError(f"Unknown include segment_id '{sid}'", "include_segment_ids")
            seen[sid] = False
        for sid in exc_list:
            if not isinstance(sid, str) or seg_repo.get(conn, sid) is None:
                raise ValidationError(f"Unknown exclude segment_id '{sid}'", "exclude_segment_ids")
            if sid in seen and not seen[sid]:
                raise ValidationError("A segment cannot be both included and excluded", "exclude_segment_ids")
            seen[sid] = True
        return list(seen.items())

    def _resolve_variants(
        self,
        conn: sqlite3.Connection,
        campaign_id: str,
        channel: str,
        raw_variants: Any,
    ) -> list[dict[str, Any]]:
        if not isinstance(raw_variants, list) or not raw_variants:
            raise ValidationError("variants must be a non-empty list", "variants")
        total_pct = 0
        resolved: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_variants):
            if not isinstance(item, dict):
                raise ValidationError("each variant must be an object", "variants")
            name = optional_str(item, "name", max_len=64) or f"variant_{idx + 1}"
            traffic_pct = require_int(item, "traffic_pct", minimum=1, maximum=100)
            total_pct += traffic_pct

            version_id = optional_str(item, "template_version_id", max_len=64)
            template_id = optional_str(item, "template_id", max_len=64)
            if version_id:
                ver = tpl_repo.get_version_by_id(conn, version_id)
                if ver is None:
                    raise ValidationError("template_version_id not found", "variants")
                tpl = tpl_repo.get(conn, ver["template_id"])
            elif template_id:
                tpl = tpl_repo.get(conn, template_id)
                if tpl is None:
                    raise ValidationError("template_id not found", "variants")
                ver = tpl_repo.get_version(conn, template_id, tpl["current_version"])
                if ver is None:
                    raise ValidationError("template has no versions", "variants")
                version_id = str(ver["id"])
            else:
                raise ValidationError("variant requires template_id or template_version_id", "variants")

            if tpl is None or tpl["channel"] != channel:
                raise ValidationError("variant template channel must match campaign channel", "variants")

            resolved.append(
                {
                    "id": new_id(),
                    "campaign_id": campaign_id,
                    "name": name,
                    "template_version_id": version_id,
                    "traffic_pct": traffic_pct,
                }
            )
        if total_pct != 100:
            raise ValidationError("variant traffic_pct values must sum to 100", "variants")
        return resolved

    def create(self, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        name = require_str(data, "name", max_len=140)
        channel = require_channel(data)
        scheduled_at = _parse_scheduled_at(optional_str(data, "scheduled_at", max_len=64))
        budget = optional_number(data, "budget", minimum=0.0) or 0.0
        owner_id = optional_str(data, "owner_id", max_len=64) or actor_id
        campaign_id = new_id()
        now = utcnow_text()
        with self.db.transaction() as conn:
            links = self._resolve_segments(conn, data.get("include_segment_ids"), data.get("exclude_segment_ids"))
            variants = self._resolve_variants(conn, campaign_id, channel, data.get("variants"))
            repo.insert_campaign(
                conn,
                {
                    "id": campaign_id,
                    "name": name,
                    "channel": channel,
                    "status": "draft",
                    "scheduled_at": scheduled_at,
                    "budget": budget,
                    "owner_id": owner_id,
                    "version": 1,
                    "parent_id": None,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            for v in variants:
                repo.insert_variant(conn, v)
            for seg_id, is_exc in links:
                repo.insert_segment_link(conn, campaign_id, seg_id, is_exc)
        return self.get(campaign_id)

    def list_campaigns(self, status: str | None = None) -> list[dict[str, Any]]:
        if status and status not in ALLOWED_TRANSITIONS:
            raise APIError(400, "bad_request", "Invalid campaign status filter")
        with self.db.connection() as conn:
            rows = repo.list_all(conn, status=status)
            return [
                campaign_dict(
                    row,
                    variants=repo.get_variants(conn, row["id"]),
                    segments=[
                        {"segment_id": s["segment_id"], "name": s["name"], "is_exclusion": s["is_exclusion"]}
                        for s in repo.get_segment_links(conn, row["id"])
                    ],
                    audience_count=repo.count_audience(conn, row["id"]),
                )
                for row in rows
            ]

    def get(self, campaign_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get(conn, campaign_id)
            if row is None:
                raise APIError(404, "not_found", "Campaign not found")
            return campaign_dict(
                row,
                variants=repo.get_variants(conn, campaign_id),
                segments=[
                    {"segment_id": s["segment_id"], "name": s["name"], "is_exclusion": s["is_exclusion"]}
                    for s in repo.get_segment_links(conn, campaign_id)
                ],
                audience_count=repo.count_audience(conn, campaign_id),
            )

    def update(self, campaign_id: str, data: dict[str, Any]) -> dict[str, Any]:
        with self.db.transaction() as conn:
            current = repo.get(conn, campaign_id)
            if current is None:
                raise APIError(404, "not_found", "Campaign not found")
            if current["status"] != "draft":
                raise APIError(409, "conflict", "Only draft campaigns can be edited")
            fields: dict[str, Any] = {}
            if "name" in data:
                fields["name"] = require_str(data, "name", max_len=140)
            if "scheduled_at" in data:
                fields["scheduled_at"] = _parse_scheduled_at(optional_str(data, "scheduled_at", max_len=64))
            if "budget" in data:
                fields["budget"] = optional_number(data, "budget", minimum=0.0) or 0.0
            if "owner_id" in data:
                fields["owner_id"] = optional_str(data, "owner_id", max_len=64)
            if "include_segment_ids" in data or "exclude_segment_ids" in data:
                links = self._resolve_segments(conn, data.get("include_segment_ids"), data.get("exclude_segment_ids"))
                repo.replace_segments(conn, campaign_id, links)
            if "variants" in data:
                variants = self._resolve_variants(conn, campaign_id, current["channel"], data.get("variants"))
                repo.replace_variants(conn, campaign_id, variants)
            if fields or "include_segment_ids" in data or "exclude_segment_ids" in data or "variants" in data:
                fields["updated_at"] = utcnow_text()
                fields["version"] = int(current["version"]) + 1
                repo.update_fields(conn, campaign_id, fields)
            else:
                raise APIError(400, "bad_request", "No fields to update")
        return self.get(campaign_id)

    def launch(self, campaign_id: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = data or {}
        expected_version = optional_int(payload, "version", minimum=1)
        now_dt = utcnow()
        now = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        with self.db.transaction() as conn:
            row = repo.get(conn, campaign_id)
            if row is None:
                raise APIError(404, "not_found", "Campaign not found")
            current_status = str(row["status"])
            current_version = int(row["version"])
            if expected_version is not None and expected_version != current_version:
                raise APIError(409, "conflict", "Campaign was modified concurrently (version mismatch)")

            scheduled_at = row["scheduled_at"]
            target_status = "scheduled" if scheduled_at and parse_utc(scheduled_at) > now_dt else "running"
            _validate_transition(current_status, target_status)

            updated = repo.transition_status_optimistic(
                conn,
                campaign_id,
                expected_version=current_version,
                expected_status=current_status,
                new_status=target_status,
                updated_at=now,
                launched_at=now,
            )
            if updated == 0:
                raise APIError(409, "conflict", "Campaign was launched or modified concurrently")

            variants = repo.get_variants(conn, campaign_id)
            segments = repo.get_segment_links(conn, campaign_id)
            if not variants or not segments:
                raise APIError(422, "validation_error", "Campaign requires at least one segment and variant")

            include_rules = [s["rules"] for s in segments if not s["is_exclusion"]]
            exclude_rules = [s["rules"] for s in segments if s["is_exclusion"]]
            if not include_rules:
                raise APIError(422, "validation_error", "Campaign requires at least one included segment")

            customer_ids = repo.compute_opted_in_audience_ids(
                conn,
                channel=str(row["channel"]),
                include_rules=include_rules,
                exclude_rules=exclude_rules,
            )
            if customer_ids:
                # Deterministic cumulative traffic split by traffic_pct.
                ranges: list[tuple[int, dict[str, Any]]] = []
                cumulative = 0
                for v in variants:
                    cumulative += int(v["traffic_pct"])
                    ranges.append((cumulative, v))

                audience_rows: list[tuple[str, str, str, str]] = []
                message_rows: list[tuple[str, str, str, str, str, str, str, str, str, str]] = []
                next_attempt = scheduled_at if target_status == "scheduled" else now
                total_customers = len(customer_ids)
                for idx, cust_id in enumerate(customer_ids):
                    bucket = ((idx * 100) // total_customers) + 1
                    chosen = ranges[-1][1]
                    for cutoff, variant in ranges:
                        if bucket <= cutoff:
                            chosen = variant
                            break
                    audience_rows.append((campaign_id, cust_id, str(chosen["id"]), now))
                    message_rows.append(
                        (
                            new_id(),
                            campaign_id,
                            cust_id,
                            str(chosen["id"]),
                            str(chosen["template_version_id"]),
                            str(row["channel"]),
                            next_attempt,
                            now,
                            now,
                        )
                    )
                repo.insert_audience_batch(conn, audience_rows)
                repo.insert_messages_batch(conn, message_rows)
        return self.get(campaign_id)

    def transition(self, campaign_id: str, target_status: str) -> dict[str, Any]:
        now = utcnow_text()
        with self.db.transaction() as conn:
            row = repo.get(conn, campaign_id)
            if row is None:
                raise APIError(404, "not_found", "Campaign not found")
            current_status = str(row["status"])
            _validate_transition(current_status, target_status)
            updated = repo.transition_status_optimistic(
                conn,
                campaign_id,
                expected_version=int(row["version"]),
                expected_status=current_status,
                new_status=target_status,
                updated_at=now,
            )
            if updated == 0:
                raise APIError(409, "conflict", "Campaign state changed concurrently")
            if target_status == "cancelled":
                repo.cancel_queued_messages(conn, campaign_id, now)
        return self.get(campaign_id)

    def clone(self, campaign_id: str, actor_id: str | None = None) -> dict[str, Any]:
        now = utcnow_text()
        new_campaign_id = new_id()
        with self.db.transaction() as conn:
            original = repo.get(conn, campaign_id)
            if original is None:
                raise APIError(404, "not_found", "Campaign not found")
            variants = repo.get_variants(conn, campaign_id)
            segments = repo.get_segment_links(conn, campaign_id)
            repo.insert_campaign(
                conn,
                {
                    "id": new_campaign_id,
                    "name": f"{original['name']} (copy)",
                    "channel": original["channel"],
                    "status": "draft",
                    "scheduled_at": None,
                    "budget": original["budget"],
                    "owner_id": actor_id or original["owner_id"],
                    "version": 1,
                    "parent_id": campaign_id,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            for v in variants:
                repo.insert_variant(
                    conn,
                    {
                        "id": new_id(),
                        "campaign_id": new_campaign_id,
                        "name": v["name"],
                        "template_version_id": v["template_version_id"],
                        "traffic_pct": v["traffic_pct"],
                    },
                )
            for s in segments:
                repo.insert_segment_link(conn, new_campaign_id, s["segment_id"], s["is_exclusion"])
        return self.get(new_campaign_id)

    def list_audience(self, campaign_id: str, limit: int = 100) -> list[dict[str, Any]]:
        if limit < 1 or limit > 500:
            raise APIError(400, "bad_request", "limit must be between 1 and 500")
        with self.db.connection() as conn:
            if repo.get(conn, campaign_id) is None:
                raise APIError(404, "not_found", "Campaign not found")
            return repo.list_audience(conn, campaign_id, limit=limit)
