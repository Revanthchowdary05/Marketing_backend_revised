"""Shared validators. Every request body goes through these before a service runs."""

from __future__ import annotations

import re
from typing import Any

from app.core.errors import ValidationError

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CHANNELS = ("email", "sms", "push")
CONSENT_STATUSES = ("opted_in", "opted_out")
ROLES = ("admin", "manager", "marketer", "viewer")


def as_object(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValidationError("Body must be an object")
    return data


def require_str(data: dict[str, Any], field: str, *, min_len: int = 1, max_len: int = 200) -> str:
    value = data.get(field)
    if not isinstance(value, str):
        raise ValidationError(f"{field} is required and must be a string", field)
    value = value.strip()
    if len(value) < min_len or len(value) > max_len:
        raise ValidationError(f"{field} must be between {min_len} and {max_len} characters", field)
    return value


def optional_str(data: dict[str, Any], field: str, *, max_len: int = 200) -> str | None:
    if field not in data or data[field] is None:
        return None
    value = data[field]
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string", field)
    value = value.strip()
    if len(value) > max_len:
        raise ValidationError(f"{field} must be at most {max_len} characters", field)
    return value


def require_email(data: dict[str, Any], field: str = "email") -> str:
    value = require_str(data, field, max_len=320).lower()
    if not EMAIL_RE.match(value):
        raise ValidationError("email is not a valid address", field)
    return value


def optional_email(data: dict[str, Any], field: str = "email") -> str | None:
    if field not in data or data[field] is None:
        return None
    value = require_str(data, field, max_len=320).lower()
    if not EMAIL_RE.match(value):
        raise ValidationError("email is not a valid address", field)
    return value


def require_password(data: dict[str, Any]) -> str:
    value = data.get("password")
    if not isinstance(value, str) or len(value) < 8 or len(value) > 200:
        raise ValidationError("password must be between 8 and 200 characters", "password")
    return value


def require_role(data: dict[str, Any], field: str = "role") -> str:
    value = require_str(data, field, max_len=32)
    if value not in ROLES:
        raise ValidationError("role must be admin, manager, marketer, or viewer", field)
    return value


def require_channel(data: dict[str, Any], field: str = "channel") -> str:
    value = require_str(data, field, max_len=16)
    if value not in CHANNELS:
        raise ValidationError("channel must be email, sms, or push", field)
    return value


def require_choice(data: dict[str, Any], field: str, choices: tuple[str, ...] | set[str]) -> str:
    value = require_str(data, field, max_len=64)
    if value not in choices:
        allowed = ", ".join(sorted(choices))
        raise ValidationError(f"{field} must be one of: {allowed}", field)
    return value


def optional_attributes(data: dict[str, Any]) -> dict[str, Any] | None:
    if "attributes" not in data or data["attributes"] is None:
        return None
    value = data["attributes"]
    if not isinstance(value, dict):
        raise ValidationError("attributes must be an object", "attributes")
    cleaned: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", key):
            raise ValidationError("attribute names must be short identifiers", "attributes")
        if isinstance(item, bool) or item is None or isinstance(item, (dict, list)):
            if not isinstance(item, bool):
                raise ValidationError("attribute values must be strings, numbers, or booleans", "attributes")
        elif not isinstance(item, (str, int, float)):
            raise ValidationError("attribute values must be strings, numbers, or booleans", "attributes")
        if isinstance(item, str) and len(item) > 500:
            raise ValidationError("attribute values must be at most 500 characters", "attributes")
        cleaned[key] = item
    return cleaned


def optional_tags(data: dict[str, Any]) -> list[str] | None:
    if "tags" not in data or data["tags"] is None:
        return None
    value = data["tags"]
    if not isinstance(value, list):
        raise ValidationError("tags must be a list of strings", "tags")
    tags: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item.strip()) > 64:
            raise ValidationError("each tag must be a non-empty string up to 64 characters", "tags")
        tags.append(item.strip().lower())
    return tags


def optional_int(
    data: dict[str, Any],
    field: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    if field not in data or data[field] is None:
        return None
    value = data[field]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise ValidationError(f"{field} must be at least {minimum}", field)
    if maximum is not None and value > maximum:
        raise ValidationError(f"{field} must be at most {maximum}", field)
    return value


def require_int(
    data: dict[str, Any],
    field: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    if field not in data or data[field] is None:
        raise ValidationError(f"{field} is required", field)
    value = optional_int(data, field, minimum=minimum, maximum=maximum)
    if value is None:
        raise ValidationError(f"{field} is required", field)
    return value


def optional_number(data: dict[str, Any], field: str, *, minimum: float | None = None) -> float | None:
    if field not in data or data[field] is None:
        return None
    value = data[field]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{field} must be a number", field)
    if minimum is not None and float(value) < minimum:
        raise ValidationError(f"{field} must be at least {minimum}", field)
    return float(value)


def optional_bool(data: dict[str, Any], field: str) -> bool | None:
    if field not in data or data[field] is None:
        return None
    value = data[field]
    if not isinstance(value, bool):
        raise ValidationError(f"{field} must be a boolean", field)
    return value
