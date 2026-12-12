"""Mock email provider."""

from __future__ import annotations

from app.providers.base import BaseMockProvider


class MockEmailProvider(BaseMockProvider):
    def __init__(
        self,
        *,
        latency_ms: float = 5.0,
        failure_rate: float = 0.0,
        bounce_rate: float = 0.0,
        seed: int | None = None,
    ) -> None:
        super().__init__(
            "email",
            latency_ms=latency_ms,
            failure_rate=failure_rate,
            bounce_rate=bounce_rate,
            seed=seed,
        )

    def _validate_recipient(self, recipient: str) -> str | None:
        if not recipient or "@" not in recipient:
            return "invalid email address"
        return None
