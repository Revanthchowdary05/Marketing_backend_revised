"""API errors mapped to one JSON shape."""

from __future__ import annotations

from typing import Any


class APIError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or []


class ValidationError(APIError):
    def __init__(self, message: str, field: str = "body") -> None:
        super().__init__(
            422,
            "validation_error",
            "Request validation failed",
            [{"field": field, "message": message}],
        )

    @classmethod
    def from_fields(cls, details: list[dict[str, str]]) -> "ValidationError":
        error = cls("Request validation failed")
        error.details = details
        return error
