"""UTC timestamps stored as ISO-8601 text."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def utcnow_text() -> str:
    return utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_utc(value: str) -> datetime:
    text = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def add_seconds(seconds: float, start: datetime | None = None) -> str:
    base = start or utcnow()
    return (base + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def add_days(days: int, start: datetime | None = None) -> str:
    base = start or utcnow()
    return (base + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
