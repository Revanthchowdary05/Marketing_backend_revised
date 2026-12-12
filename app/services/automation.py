"""Event-triggered messages and resumable multi-step automation sequences."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.core.clock import add_seconds, utcnow_text
from app.core.errors import APIError, ValidationError
from app.core.ids import new_id
from app.db.connection import Database
from app.repositories.automation import AutomationRepository
from app.repositories.customers import CustomerRepository
from app.repositories.messages import MessageRepository
from app.repositories.templates import TemplateRepository
from app.schemas.validators import optional_bool, require_channel, require_int, require_str
from app.segments.compiler import compile_segment_rules
from app.services.consent import is_customer_opted_in

repo = AutomationRepository()
tpl_repo = TemplateRepository()
msg_repo = MessageRepository()
cust_repo = CustomerRepository()


class AutomationService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create_sequence(self, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        name = require_str(data, "name", max_len=140)
        trigger_event = require_str(data, "trigger_event", max_len=80)
        is_active = optional_bool(data, "is_active")
        raw_steps = data.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            raise ValidationError("steps must be a non-empty list", "steps")

        seq_id = new_id()
        now = utcnow_text()
        parsed_steps: list[dict[str, Any]] = []
        with self.db.transaction() as conn:
            for idx, step in enumerate(raw_steps):
                if not isinstance(step, dict):
                    raise ValidationError("each step must be an object", "steps")
                delay_minutes = require_int(step, "delay_minutes", minimum=0, maximum=525600) if "delay_minutes" in step else 0
                channel = require_channel(step)
                template_id = require_str(step, "template_id", max_len=64)
                tpl = tpl_repo.get(conn, template_id)
                if tpl is None:
                    raise ValidationError(f"template_id '{template_id}' not found", "steps")
                if tpl["channel"] != channel:
                    raise ValidationError("step template channel must match step channel", "steps")
                condition = step.get("condition")
                if condition is not None:
                    compile_segment_rules(condition)
                parsed_steps.append(
                    {
                        "id": new_id(),
                        "sequence_id": seq_id,
                        "position": idx,
                        "delay_minutes": delay_minutes,
                        "channel": channel,
                        "template_id": template_id,
                        "condition": condition,
                    }
                )
            try:
                repo.insert_sequence(
                    conn,
                    {
                        "id": seq_id,
                        "name": name,
                        "trigger_event": trigger_event,
                        "is_active": True if is_active is None else is_active,
                        "created_by": actor_id,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                for s in parsed_steps:
                    repo.insert_step(conn, s)
            except sqlite3.IntegrityError as exc:
                raise APIError(409, "conflict", "A sequence with this name already exists") from exc
        return self.get_sequence(seq_id)

    def list_sequences(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            rows = repo.list_sequences(conn)
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "trigger_event": r["trigger_event"],
                    "is_active": bool(r["is_active"]),
                    "created_by": r["created_by"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                    "steps": repo.get_steps(conn, r["id"]),
                }
                for r in rows
            ]

    def get_sequence(self, sequence_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get_sequence(conn, sequence_id)
            if row is None:
                raise APIError(404, "not_found", "Sequence not found")
            steps = repo.get_steps(conn, sequence_id)
            enrollments = repo.list_enrollments(conn, sequence_id)
        return {
            "id": row["id"],
            "name": row["name"],
            "trigger_event": row["trigger_event"],
            "is_active": bool(row["is_active"]),
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "steps": steps,
            "enrollments": enrollments,
        }

    def enroll(self, sequence_id: str, customer_id: str) -> dict[str, Any]:
        now = utcnow_text()
        with self.db.transaction() as conn:
            seq = repo.get_sequence(conn, sequence_id)
            if seq is None:
                raise APIError(404, "not_found", "Sequence not found")
            if cust_repo.get(conn, customer_id) is None:
                raise APIError(404, "not_found", "Customer not found")
            steps = repo.get_steps(conn, sequence_id)
            first_delay = int(steps[0]["delay_minutes"]) * 60 if steps else 0
            next_run_at = add_seconds(first_delay) if first_delay > 0 else now
            inserted = repo.insert_enrollment_ignore(
                conn,
                enrollment_id=new_id(),
                sequence_id=sequence_id,
                customer_id=customer_id,
                next_run_at=next_run_at,
                now=now,
            )
        return {"sequence_id": sequence_id, "customer_id": customer_id, "enrolled": inserted > 0}

    def emit_event(self, data: dict[str, Any]) -> dict[str, Any]:
        event_type = require_str(data, "event_type", max_len=80)
        customer_id = require_str(data, "customer_id", max_len=64)
        payload = data.get("payload") or {}
        if not isinstance(payload, dict):
            raise ValidationError("payload must be an object", "payload")
        event_id = new_id()
        now = utcnow_text()
        with self.db.transaction() as conn:
            if cust_repo.get(conn, customer_id) is None:
                raise APIError(404, "not_found", "Customer not found")
            repo.insert_domain_event(
                conn,
                event_id=event_id,
                event_type=event_type,
                aggregate_type="customer",
                aggregate_id=customer_id,
                payload={"customer_id": customer_id, **payload},
                created_at=now,
            )
        return {"id": event_id, "event_type": event_type, "customer_id": customer_id, "status": "pending"}

    def list_events(self, status: str | None = None) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            return repo.list_domain_events(conn, status=status)

    def process_pending_events(self) -> int:
        now = utcnow_text()
        processed = 0
        with self.db.transaction() as conn:
            events = repo.fetch_pending_events(conn, limit=50)
            for evt in events:
                event_type = str(evt["event_type"])
                payload = json.loads(evt["payload"] or "{}")
                customer_id = payload.get("customer_id") or evt["aggregate_id"]
                if customer_id and cust_repo.get(conn, str(customer_id)) is not None:
                    sequences = repo.find_active_sequences_by_trigger(conn, event_type)
                    for seq in sequences:
                        steps = repo.get_steps(conn, seq["id"])
                        if not steps:
                            continue
                        delay_sec = int(steps[0]["delay_minutes"]) * 60
                        next_run = add_seconds(delay_sec) if delay_sec > 0 else now
                        repo.insert_enrollment_ignore(
                            conn,
                            enrollment_id=new_id(),
                            sequence_id=seq["id"],
                            customer_id=str(customer_id),
                            next_run_at=next_run,
                            now=now,
                        )
                repo.mark_event_status(conn, evt["id"], "processed", now)
                processed += 1
        return processed

    def advance_due_enrollments(self) -> int:
        now = utcnow_text()
        advanced = 0
        with self.db.transaction() as conn:
            enrollments = repo.fetch_due_enrollments(conn, now, limit=50)
            for enr in enrollments:
                seq_id = str(enr["sequence_id"])
                cust_id = str(enr["customer_id"])
                pos = int(enr["current_step"])
                steps = repo.get_steps(conn, seq_id)
                if pos >= len(steps):
                    repo.advance_enrollment(
                        conn, enr["id"], current_step=pos, next_run_at=now, status="completed", updated_at=now
                    )
                    advanced += 1
                    continue

                step = steps[pos]
                should_send = True
                if step["condition"] is not None:
                    where_sql, params = compile_segment_rules(step["condition"])
                    should_send = repo.customer_matches_where(conn, cust_id, where_sql, params)
                if should_send and is_customer_opted_in(conn, cust_id, str(step["channel"])):
                    tpl = tpl_repo.get(conn, str(step["template_id"]))
                    if tpl is not None:
                        ver = tpl_repo.get_version(conn, tpl["id"], tpl["current_version"])
                        if ver is not None:
                            msg_repo.insert_single_message(
                                conn,
                                {
                                    "id": new_id(),
                                    "campaign_id": None,
                                    "customer_id": cust_id,
                                    "variant_id": None,
                                    "template_version_id": ver["id"],
                                    "channel": step["channel"],
                                    "next_attempt_at": now,
                                    "created_at": now,
                                    "updated_at": now,
                                },
                            )

                next_pos = pos + 1
                if next_pos >= len(steps):
                    repo.advance_enrollment(
                        conn, enr["id"], current_step=next_pos, next_run_at=now, status="completed", updated_at=now
                    )
                else:
                    next_delay_sec = int(steps[next_pos]["delay_minutes"]) * 60
                    next_run = add_seconds(next_delay_sec) if next_delay_sec > 0 else now
                    repo.advance_enrollment(
                        conn, enr["id"], current_step=next_pos, next_run_at=next_run, status="active", updated_at=now
                    )
                advanced += 1
        return advanced
