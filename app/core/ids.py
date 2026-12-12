"""Identifiers and keyset cursors."""

from __future__ import annotations

import base64
import json
import uuid

from app.core.errors import APIError


def new_id() -> str:
    return str(uuid.uuid4())


def encode_cursor(sort_value: str, row_id: str) -> str:
    raw = json.dumps({"v": sort_value, "id": row_id}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[str, str]:
    try:
        padding = "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(cursor + padding))
        value = data["v"]
        row_id = data["id"]
        if not isinstance(value, str) or not isinstance(row_id, str):
            raise ValueError("cursor shape")
        return value, row_id
    except (KeyError, ValueError, json.JSONDecodeError, TypeError) as exc:
        raise APIError(400, "bad_request", "Pagination cursor is invalid") from exc
