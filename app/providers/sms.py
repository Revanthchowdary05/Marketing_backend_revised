"""Mock SMS provider."""

from __future__ import annotations

from app.providers.base import BaseMockProvider


class MockSmsProvider(BaseMockProvider):
    def __init__(
        self,
        *,
        latency_ms: float = 5.0,
        failure_rate: float = 0.0,
        bounce_rate: float = 0.0,
        seed: int | None = None,
    ) -> None:
        super().__init__(
            "sms",
            latency_ms=latency_ms,
            failure_rate=failure_rate,
            bounce_rate=bounce_rate,
            seed=seed,
        )

    def _validate_recipient(self, recipient: str) -> str | None:
        digits = "".join(ch for ch in (recipient or "") if ch.isdigit())
        if len(digits) < 7:
            return "invalid phone number"
        return None
