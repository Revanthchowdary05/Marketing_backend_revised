"""Message templates, version history, and safe double-brace rendering."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from app.core.clock import utcnow_text
from app.core.errors import APIError, ValidationError
from app.core.ids import new_id
from app.db.connection import Database
from app.repositories.templates import TemplateRepository, template_dict, version_dict
from app.schemas.validators import optional_bool, optional_int, optional_str, require_channel, require_str
from app.services.customers import CustomerService

VAR_PATTERN = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)\s*\}\}")
repo = TemplateRepository()


def _resolve_var(name: str, context: dict[str, Any]) -> tuple[bool, str]:
    if name in context and context[name] is not None and not isinstance(context[name], (dict, list)):
        return True, str(context[name])
    if name.startswith("attributes.") or name.startswith("attr."):
        key = name.split(".", 1)[1]
        attrs = context.get("attributes") or {}
        if isinstance(attrs, dict) and key in attrs and attrs[key] is not None:
            return True, str(attrs[key])
    return False, ""


def render_template_text(
    text: str,
    context: dict[str, Any],
    *,
    strict: bool = False,
) -> tuple[str, list[str]]:
    """Render {{var}} placeholders safely without executing any code."""
    missing: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        var_name = match.group(1)
        found, value = _resolve_var(var_name, context)
        if not found:
            if var_name not in missing:
                missing.append(var_name)
            return ""
        return value

    rendered = VAR_PATTERN.sub(_replace, text)
    if strict and missing:
        raise ValidationError(f"Missing template variables: {', '.join(missing)}", "variables")
    return rendered, missing


class TemplateService:
    def __init__(self, db: Database, customers: CustomerService) -> None:
        self.db = db
        self.customers = customers

    def create(self, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        name = require_str(data, "name", max_len=120)
        channel = require_channel(data)
        subject = optional_str(data, "subject", max_len=300) or ""
        body = require_str(data, "body", max_len=20000)
        now = utcnow_text()
        template_id = new_id()
        version_id = new_id()
        try:
            with self.db.transaction() as conn:
                repo.insert_template(
                    conn,
                    {
                        "id": template_id,
                        "name": name,
                        "channel": channel,
                        "current_version": 1,
                        "created_by": actor_id,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                repo.insert_version(
                    conn,
                    {
                        "id": version_id,
                        "template_id": template_id,
                        "version": 1,
                        "subject": subject,
                        "body": body,
                        "created_by": actor_id,
                        "created_at": now,
                    },
                )
        except sqlite3.IntegrityError as exc:
            raise APIError(409, "conflict", "A template with this name already exists") from exc
        return self.get(template_id)

    def list_templates(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            rows = repo.list_all(conn)
            result = []
            for row in rows:
                latest = repo.get_version(conn, row["id"], row["current_version"])
                result.append(template_dict(row, latest))
            return result

    def get(self, template_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get(conn, template_id)
            if row is None:
                raise APIError(404, "not_found", "Template not found")
            latest = repo.get_version(conn, template_id, row["current_version"])
            versions = [version_dict(item) for item in repo.list_versions(conn, template_id)]
        data = template_dict(row, latest)
        data["versions"] = versions
        return data

    def update(self, template_id: str, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        name = optional_str(data, "name", max_len=120) if "name" in data else None
        has_subject = "subject" in data
        has_body = "body" in data
        if name is None and not has_subject and not has_body:
            raise APIError(400, "bad_request", "Provide name, subject, or body to update")
        subject_in = optional_str(data, "subject", max_len=300) if has_subject else None
        body_in = require_str(data, "body", max_len=20000) if has_body else None
        now = utcnow_text()
        try:
            with self.db.transaction() as conn:
                current = repo.get(conn, template_id)
                if current is None:
                    raise APIError(404, "not_found", "Template not found")
                latest = repo.get_version(conn, template_id, current["current_version"])
                next_version = int(current["current_version"]) + 1
                subject = (subject_in if subject_in is not None else "") if has_subject else (latest["subject"] if latest else "")
                body = body_in if body_in is not None else (latest["body"] if latest else "")
                repo.insert_version(
                    conn,
                    {
                        "id": new_id(),
                        "template_id": template_id,
                        "version": next_version,
                        "subject": subject,
                        "body": body,
                        "created_by": actor_id,
                        "created_at": now,
                    },
                )
                repo.bump_version(conn, template_id, next_version, now, name=name)
        except sqlite3.IntegrityError as exc:
            raise APIError(409, "conflict", "A template with this name already exists") from exc
        return self.get(template_id)

    def list_versions(self, template_id: str) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            if repo.get(conn, template_id) is None:
                raise APIError(404, "not_found", "Template not found")
            return [version_dict(item) for item in repo.list_versions(conn, template_id)]

    def preview(self, template_id: str, data: dict[str, Any]) -> dict[str, Any]:
        customer_id = require_str(data, "customer_id", max_len=64)
        version_num = optional_int(data, "version", minimum=1)
        strict = bool(optional_bool(data, "strict") or False)
        extra_vars = data.get("variables")
        if extra_vars is not None and not isinstance(extra_vars, dict):
            raise ValidationError("variables must be an object", "variables")
        customer = self.customers.get(customer_id)
        context = dict(customer)
        if extra_vars:
            context.update(extra_vars)
        with self.db.connection() as conn:
            tpl = repo.get(conn, template_id)
            if tpl is None:
                raise APIError(404, "not_found", "Template not found")
            target_version = version_num or int(tpl["current_version"])
            ver = repo.get_version(conn, template_id, target_version)
            if ver is None:
                raise APIError(404, "not_found", "Template version not found")
        rendered_subject, missing_sub = render_template_text(ver["subject"], context, strict=strict)
        rendered_body, missing_body = render_template_text(ver["body"], context, strict=strict)
        missing = list(dict.fromkeys(missing_sub + missing_body))
        return {
            "template_id": template_id,
            "version": target_version,
            "channel": tpl["channel"],
            "customer_id": customer_id,
            "subject": rendered_subject,
            "body": rendered_body,
            "missing_variables": missing,
        }
