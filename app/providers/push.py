"""Mock push notification provider."""

from __future__ import annotations

from app.providers.base import BaseMockProvider


class MockPushProvider(BaseMockProvider):
    def __init__(
        self,
        *,
        latency_ms: float = 5.0,
        failure_rate: float = 0.0,
        bounce_rate: float = 0.0,
        seed: int | None = None,
    ) -> None:
        super().__init__(
            "push",
            latency_ms=latency_ms,
            failure_rate=failure_rate,
            bounce_rate=bounce_rate,
            seed=seed,
        )
