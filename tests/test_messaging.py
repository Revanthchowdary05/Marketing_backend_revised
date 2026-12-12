"""Milestone 5 tests: messaging engine, mock providers, retries, dead-letter, unsubscribe mid-send, crash recovery."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
import unittest
from dataclasses import replace

from app.core.clock import add_seconds, utcnow_text
from app.providers.email import MockEmailProvider
from app.providers.push import MockPushProvider
from app.providers.sms import MockSmsProvider
from app.workers.scheduler import Scheduler
from app.workers.sender import SendEngine
from tests.support import ApiTestCase


class MessagingTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.token = self.register_and_login("m5-admin@example.com", role="admin")["access_token"]

    def _launch_campaign(self, count: int = 3, channel: str = "email") -> tuple[str, list[str]]:
        c_ids: list[str] = []
        for idx in range(count):
            _, cust, _ = self.request(
                "POST",
                "/customers",
                {
                    "email": f"msg{idx}@example.com",
                    "first_name": f"Msg{idx}",
                    "last_name": "User",
                    "phone": f"+1555100{idx:04d}",
                    "tags": ["m5"],
                },
                token=self.token,
            )
            assert isinstance(cust, dict)
            c_ids.append(cust["id"])
            self.request("PUT", f"/customers/{cust['id']}/consents/{channel}", {"status": "opted_in"}, token=self.token)

        _, seg, _ = self.request(
            "POST",
            "/segments",
            {"name": f"M5-{channel}-{count}", "rules": {"field": "tag", "operator": "eq", "value": "m5"}},
            token=self.token,
        )
        assert isinstance(seg, dict)
        _, tpl, _ = self.request(
            "POST",
            "/templates",
            {"name": f"TPL-{channel}-{count}", "channel": channel, "subject": "Hi", "body": "Hello {{first_name}}"},
            token=self.token,
        )
        assert isinstance(tpl, dict)
        _, camp, _ = self.request(
            "POST",
            "/campaigns",
            {
                "name": f"Camp-{channel}",
                "channel": channel,
                "include_segment_ids": [seg["id"]],
                "variants": [{"name": "A", "template_id": tpl["id"], "traffic_pct": 100}],
            },
            token=self.token,
        )
        assert isinstance(camp, dict)
        self.request("POST", f"/campaigns/{camp['id']}/launch", {}, token=self.token)
        return camp["id"], c_ids

    def test_concurrent_workers_never_claim_same_row_and_deliver_once(self) -> None:
        camp_id, _ = self._launch_campaign(count=6, channel="email")
        shared_email = MockEmailProvider(latency_ms=10.0, seed=42)
        providers = {"email": shared_email, "sms": MockSmsProvider(seed=42), "push": MockPushProvider(seed=42)}
        s1 = SendEngine(self.db, replace(self.settings, send_batch_size=3), providers=providers, worker_id="w1")
        s2 = SendEngine(self.db, replace(self.settings, send_batch_size=3), providers=providers, worker_id="w2")

        async def _run() -> tuple[int, int]:
            return await asyncio.gather(s1.process_once(), s2.process_once())

        n1, n2 = asyncio.run(_run())
        self.assertEqual(n1 + n2, 6)
        self.assertEqual(len(shared_email.sent_keys), 6)
        self.assertEqual(len(set(shared_email.sent_keys)), 6)

        Scheduler(self.db, self.settings).tick_sync()
        _, camp, _ = self.request("GET", f"/campaigns/{camp_id}", token=self.token)
        assert isinstance(camp, dict)
        self.assertEqual(camp["status"], "completed")

    def test_retry_dead_letter_and_permanent_bounce(self) -> None:
        camp_id, _ = self._launch_campaign(count=2, channel="email")
        # 100% transient failures -> retries up to max_send_attempts (3) then dead-letter
        always_fail = MockEmailProvider(latency_ms=0.0, failure_rate=1.0, seed=1)
        engine = SendEngine(
            self.db,
            replace(self.settings, max_send_attempts=3),
            providers={"email": always_fail, "sms": MockSmsProvider(), "push": MockPushProvider()},
            backoff_base_seconds=0.0,
            seed=1,
        )
        for _ in range(3):
            # Force next_attempt_at <= now so backoff doesn't delay unit test
            with self.db.transaction() as conn:
                conn.execute("UPDATE messages SET next_attempt_at = ?", (utcnow_text(),))
            asyncio.run(engine.process_once())

        _, msgs, _ = self.request("GET", f"/messages?campaign_id={camp_id}", token=self.token)
        assert isinstance(msgs, dict)
        self.assertEqual({m["status"] for m in msgs["data"]}, {"dead"})
        self.assertTrue(all(m["attempts"] == 3 for m in msgs["data"]))

        # Manual retry endpoint re-queues a dead message and a healthy provider delivers it
        m0_id = msgs["data"][0]["id"]
        s, retried, _ = self.request("POST", f"/messages/{m0_id}/retry", {}, token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(retried, dict)
        self.assertEqual(retried["status"], "queued")

        healthy = SendEngine(self.db, self.settings, providers={"email": MockEmailProvider(latency_ms=0.0), "sms": MockSmsProvider(), "push": MockPushProvider()})
        asyncio.run(healthy.process_once())
        _, after, _ = self.request("GET", f"/messages/{m0_id}", token=self.token)
        assert isinstance(after, dict)
        self.assertEqual(after["status"], "sent")

        # Permanent bounce fails immediately on attempt 1 (no retry)
        m1_id = msgs["data"][1]["id"]
        self.request("POST", f"/messages/{m1_id}/retry", {}, token=self.token)
        bouncer = SendEngine(
            self.db,
            self.settings,
            providers={"email": MockEmailProvider(latency_ms=0.0, bounce_rate=1.0, seed=7), "sms": MockSmsProvider(), "push": MockPushProvider()},
        )
        asyncio.run(bouncer.process_once())
        _, bounced, _ = self.request("GET", f"/messages/{m1_id}", token=self.token)
        assert isinstance(bounced, dict)
        self.assertEqual(bounced["status"], "failed")
        self.assertEqual(bounced["attempts"], 1)

    def test_unsubscribe_mid_send_marks_skipped(self) -> None:
        camp_id, c_ids = self._launch_campaign(count=2, channel="email")
        # Customer 0 unsubscribes AFTER launch, BEFORE worker sends
        self.request("PUT", f"/customers/{c_ids[0]}/consents/email", {"status": "opted_out"}, token=self.token)

        email_provider = MockEmailProvider(latency_ms=0.0, seed=10)
        engine = SendEngine(
            self.db,
            self.settings,
            providers={"email": email_provider, "sms": MockSmsProvider(), "push": MockPushProvider()},
        )
        asyncio.run(engine.process_once())

        _, msgs, _ = self.request("GET", f"/messages?campaign_id={camp_id}", token=self.token)
        assert isinstance(msgs, dict)
        by_cust = {m["customer_id"]: m["status"] for m in msgs["data"]}
        self.assertEqual(by_cust[c_ids[0]], "skipped")
        self.assertEqual(by_cust[c_ids[1]], "sent")
        self.assertEqual(len(email_provider.sent_keys), 1)

    def test_kill_worker_mid_batch_loses_no_messages_and_no_duplicates(self) -> None:
        camp_id, _ = self._launch_campaign(count=8, channel="email")
        # Simulate a worker dying mid-batch leaving 2 rows stuck in 'sending' with stale locked_at
        stale_ts = add_seconds(-60)
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT id FROM messages WHERE campaign_id = ? ORDER BY id LIMIT 2", (camp_id,)
            ).fetchall()
            for r in rows:
                conn.execute(
                    "UPDATE messages SET status = 'sending', locked_at = ?, worker_id = 'dead-worker' WHERE id = ?",
                    (stale_ts, r["id"]),
                )

        # Spawn real worker subprocess, let it recover stale locks and finish all 8 messages, then stop it
        env = dict(os.environ)
        env["DATABASE_PATH"] = self.settings.database_path
        env["DATA_DIR"] = self.settings.data_dir
        env["STALE_LOCK_SECONDS"] = "5"
        env["SEND_BATCH_SIZE"] = "4"
        env["EMAIL_PER_SECOND"] = "100"
        env["LOG_LEVEL"] = "WARNING"

        proc = subprocess.Popen(
            [sys.executable, "-m", "app.workers.run"],
            cwd=self.settings.root_dir,
            env=env,
        )
        try:
            deadline = time.time() + 10.0
            while time.time() < deadline:
                _, camp, _ = self.request("GET", f"/campaigns/{camp_id}", token=self.token)
                if isinstance(camp, dict) and camp["status"] == "completed":
                    break
                time.sleep(0.1)
        finally:
            proc.terminate()
            proc.wait(timeout=5)

        _, camp, _ = self.request("GET", f"/campaigns/{camp_id}", token=self.token)
        assert isinstance(camp, dict)
        self.assertEqual(camp["status"], "completed")

        _, msgs, _ = self.request("GET", f"/messages?campaign_id={camp_id}&limit=50", token=self.token)
        assert isinstance(msgs, dict)
        self.assertEqual(len(msgs["data"]), 8)
        self.assertTrue(all(m["status"] == "sent" for m in msgs["data"]))
        self.assertTrue(all(m["attempts"] == 1 for m in msgs["data"]))


if __name__ == "__main__":
    unittest.main()
