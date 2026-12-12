"""Mock and real messaging provider interface."""

from __future__ import annotations

import asyncio
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.core.ids import new_id


@dataclass(frozen=True)
class SendResult:
    status: str  # "sent" | "transient_error" | "permanent_error"
    provider_message_id: str | None = None
    error: str | None = None


class MessageProvider(ABC):
    channel: str

    @abstractmethod
    async def send(
        self,
        *,
        recipient: str,
        subject: str,
        body: str,
        idempotency_key: str,
    ) -> SendResult:
        """Deliver one message or return a structured error classification."""


class BaseMockProvider(MessageProvider):
    def __init__(
        self,
        channel: str,
        *,
        latency_ms: float = 5.0,
        failure_rate: float = 0.0,
        bounce_rate: float = 0.0,
        seed: int | None = None,
    ) -> None:
        self.channel = channel
        self.latency_ms = latency_ms
        self.failure_rate = failure_rate
        self.bounce_rate = bounce_rate
        self._rng = random.Random(seed)
        self._sent_cache: dict[str, SendResult] = {}
        self.sent_keys: list[str] = []

    def _validate_recipient(self, recipient: str) -> str | None:
        if not recipient or not recipient.strip():
            return "recipient address is missing"
        return None

    async def send(
        self,
        *,
        recipient: str,
        subject: str,
        body: str,
        idempotency_key: str,
    ) -> SendResult:
        del subject, body
        if idempotency_key in self._sent_cache:
            return self._sent_cache[idempotency_key]

        if self.latency_ms > 0:
            await asyncio.sleep(self.latency_ms / 1000.0)

        invalid_reason = self._validate_recipient(recipient)
        if invalid_reason:
            result = SendResult(status="permanent_error", error=invalid_reason)
            self._sent_cache[idempotency_key] = result
            return result

        roll = self._rng.random()
        if roll < self.bounce_rate:
            result = SendResult(status="permanent_error", error=f"{self.channel} hard bounce")
            self._sent_cache[idempotency_key] = result
            return result
        if roll < self.bounce_rate + self.failure_rate:
            # Transient failures are NOT cached so retries can succeed.
            return SendResult(status="transient_error", error=f"{self.channel} provider timeout")

        result = SendResult(status="sent", provider_message_id=f"{self.channel}_{new_id()}")
        self._sent_cache[idempotency_key] = result
        self.sent_keys.append(idempotency_key)
        return result
