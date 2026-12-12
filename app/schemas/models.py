"""Typed dataclass schemas with validation for requests and responses."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from app.schemas.validators import (
    CONSENT_STATUSES,
    optional_attributes,
    optional_str,
    optional_tags,
    require_choice,
    require_email,
    require_str,
)


@dataclass(frozen=True)
class CustomerCreateInput:
    email: str
    first_name: str
    last_name: str
    phone: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    @classmethod
    def validate(cls, data: dict[str, Any]) -> "CustomerCreateInput":
        return cls(
            email=require_email(data),
            first_name=require_str(data, "first_name", max_len=100),
            last_name=require_str(data, "last_name", max_len=100),
            phone=optional_str(data, "phone", max_len=32),
            attributes=optional_attributes(data) or {},
            tags=optional_tags(data) or [],
        )


@dataclass(frozen=True)
class CustomerResponse:
    id: str
    email: str
    first_name: str
    last_name: str
    phone: str | None
    attributes: dict[str, Any]
    tags: list[str]
    consents: list[dict[str, Any]]
    created_at: str
    updated_at: str
    deleted_at: str | None = None

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> "CustomerResponse":
        return cls(
            id=str(row["id"]),
            email=str(row["email"]),
            first_name=str(row["first_name"]),
            last_name=str(row["last_name"]),
            phone=row.get("phone"),
            attributes=dict(row.get("attributes") or {}),
            tags=list(row.get("tags") or []),
            consents=list(row.get("consents") or []),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            deleted_at=row.get("deleted_at"),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ConsentUpdateInput:
    status: str

    @classmethod
    def validate(cls, data: dict[str, Any]) -> "ConsentUpdateInput":
        return cls(status=require_choice(data, "status", set(CONSENT_STATUSES)))


@dataclass(frozen=True)
class RegisterInput:
    email: str
    password: str
    full_name: str
    role: str | None = None

    @classmethod
    def validate(cls, data: dict[str, Any]) -> "RegisterInput":
        from app.schemas.validators import require_password, require_role

        role = require_role(data) if "role" in data and data["role"] is not None else None
        return cls(
            email=require_email(data),
            password=require_password(data),
            full_name=optional_str(data, "full_name", max_len=120) or "",
            role=role,
        )


@dataclass(frozen=True)
class LoginInput:
    email: str
    password: str

    @classmethod
    def validate(cls, data: dict[str, Any]) -> "LoginInput":
        return cls(
            email=require_email(data),
            password=require_str(data, "password", min_len=1, max_len=200),
        )


@dataclass(frozen=True)
class ApiKeyCreateInput:
    name: str

    @classmethod
    def validate(cls, data: dict[str, Any]) -> "ApiKeyCreateInput":
        return cls(name=require_str(data, "name", max_len=100))
