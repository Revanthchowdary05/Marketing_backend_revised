"""Async batch message sender with semaphore concurrency, per-channel rate limit, and retries."""

from __future__ import annotations

import asyncio
import random
from typing import Any

from app.core.clock import add_seconds, utcnow_text
from app.core.config import Settings
from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.ratelimit import AsyncTokenBucket
from app.db.connection import Database
from app.providers.base import MessageProvider, SendResult
from app.providers.email import MockEmailProvider
from app.providers.push import MockPushProvider
from app.providers.sms import MockSmsProvider
from app.repositories.messages import MessageRepository
from app.services.consent import is_customer_opted_in
from app.services.templates import render_template_text

logger = get_logger("worker.sender")


def default_providers(seed: int | None = None) -> dict[str, MessageProvider]:
    return {
        "email": MockEmailProvider(seed=seed),
        "sms": MockSmsProvider(seed=seed),
        "push": MockPushProvider(seed=seed),
    }


class SendEngine:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        *,
        providers: dict[str, MessageProvider] | None = None,
        worker_id: str | None = None,
        backoff_base_seconds: float = 1.0,
        seed: int | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.worker_id = worker_id or f"worker-{new_id()[:8]}"
        self.providers = providers or default_providers(seed=seed)
        self.repo = MessageRepository()
        self.backoff_base_seconds = backoff_base_seconds
        self._rng = random.Random(seed)
        self.buckets: dict[str, AsyncTokenBucket] = {
            channel: AsyncTokenBucket(rate) for channel, rate in settings.channel_rates.items()
        }

    def _claim_sync(self) -> list[dict[str, Any]]:
        now = utcnow_text()
        with self.db.transaction() as conn:
            return self.repo.claim_batch(
                conn,
                now=now,
                worker_id=self.worker_id,
                limit=self.settings.send_batch_size,
            )

    def _load_and_check_consent_sync(
        self, customer_id: str, template_version_id: str | None, channel: str
    ) -> tuple[bool, dict[str, Any] | None, dict[str, Any] | None]:
        with self.db.connection() as conn:
            opted_in = is_customer_opted_in(conn, customer_id, channel)
            if not opted_in:
                return False, None, None
            cust, tpl = self.repo.get_delivery_context(conn, customer_id, template_version_id)
            return True, cust, tpl

    def _record_result_sync(self, msg: dict[str, Any], result: SendResult | None, skip_reason: str | None = None) -> None:
        now = utcnow_text()
        msg_id = str(msg["id"])
        with self.db.transaction() as conn:
            if skip_reason is not None:
                self.repo.mark_skipped(conn, msg_id, skip_reason, now)
                return
            assert result is not None
            if result.status == "sent":
                self.repo.mark_sent(conn, msg_id, provider_message_id=result.provider_message_id, now=now)
                return
            if result.status == "permanent_error":
                self.repo.mark_failed(conn, msg_id, result.error or "permanent delivery failure", now)
                return
            new_attempts = int(msg["attempts"]) + 1
            delay = self.backoff_base_seconds * (2 ** max(new_attempts - 1, 0)) + self._rng.uniform(0.0, 0.25)
            next_at = add_seconds(delay)
            self.repo.mark_retry_or_dead(
                conn,
                msg_id,
                new_attempts=new_attempts,
                max_attempts=self.settings.max_send_attempts,
                next_attempt_at=next_at,
                error=result.error or "transient delivery failure",
                now=now,
            )

    async def _deliver_one(self, msg: dict[str, Any], semaphore: asyncio.Semaphore) -> None:
        loop = asyncio.get_running_loop()
        channel = str(msg["channel"])
        opted_in, cust, tpl = await loop.run_in_executor(
            None,
            self._load_and_check_consent_sync,
            str(msg["customer_id"]),
            msg.get("template_version_id"),
            channel,
        )
        if not opted_in or cust is None:
            await loop.run_in_executor(None, self._record_result_sync, msg, None, "customer opted out or deleted")
            return

        subject_raw = tpl["subject"] if tpl else ""
        body_raw = tpl["body"] if tpl else ""
        subject, _ = render_template_text(subject_raw, cust, strict=False)
        body, _ = render_template_text(body_raw, cust, strict=False)

        if channel == "email":
            recipient = str(cust.get("email") or "")
        elif channel == "sms":
            recipient = str(cust.get("phone") or "")
        else:
            recipient = str((cust.get("attributes") or {}).get("push_token") or cust["id"])

        provider = self.providers[channel]
        bucket = self.buckets[channel]
        await bucket.acquire_async()
        async with semaphore:
            result = await provider.send(
                recipient=recipient,
                subject=subject,
                body=body,
                idempotency_key=f"msg:{msg['id']}",
            )
        await loop.run_in_executor(None, self._record_result_sync, msg, result, None)

    async def process_once(self) -> int:
        loop = asyncio.get_running_loop()
        batch = await loop.run_in_executor(None, self._claim_sync)
        if not batch:
            return 0
        semaphore = asyncio.Semaphore(max(1, self.settings.send_concurrency))
        await asyncio.gather(*(self._deliver_one(msg, semaphore) for msg in batch))
        logger.info("processed batch count=%s worker=%s", len(batch), self.worker_id)
        return len(batch)
