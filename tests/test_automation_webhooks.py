"""Milestone 7 tests: decoupled events, multi-step sequences, signed idempotent & out-of-order webhooks."""

from __future__ import annotations

import asyncio
import json
import unittest

from app.core.clock import utcnow_text
from app.providers.email import MockEmailProvider
from app.providers.push import MockPushProvider
from app.providers.sms import MockSmsProvider
from app.providers.webhook_simulator import build_signed_webhook_event, dispatch_webhook_event
from app.workers.scheduler import Scheduler
from app.workers.sender import SendEngine
from tests.support import ApiTestCase


class AutomationWebhookTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.token = self.register_and_login("m7-admin@example.com", role="admin")["access_token"]

    def _create_template(self, name: str, body: str) -> str:
        _, tpl, _ = self.request(
            "POST",
            "/templates",
            {"name": name, "channel": "email", "subject": name, "body": body},
            token=self.token,
        )
        assert isinstance(tpl, dict)
        return tpl["id"]

    def test_decoupled_welcome_and_resumable_multistep_sequence(self) -> None:
        t1 = self._create_template("Welcome Step 1", "Welcome {{first_name}}!")
        t2 = self._create_template("Followup Step 2", "Still here {{first_name}}!")

        s, seq, _ = self.request(
            "POST",
            "/sequences",
            {
                "name": "Welcome Flow",
                "trigger_event": "customer.created",
                "steps": [
                    {"delay_minutes": 0, "channel": "email", "template_id": t1},
                    {
                        "delay_minutes": 10,
                        "channel": "email",
                        "template_id": t2,
                        "condition": {"field": "attr.plan", "operator": "eq", "value": "pro"},
                    },
                ],
            },
            token=self.token,
        )
        self.assertEqual(s, 201)
        assert isinstance(seq, dict)

        _, cust, _ = self.request(
            "POST",
            "/customers",
            {
                "email": "welcome@example.com",
                "first_name": "Wel",
                "last_name": "Come",
                "attributes": {"plan": "pro"},
            },
            token=self.token,
        )
        assert isinstance(cust, dict)
        self.request("PUT", f"/customers/{cust['id']}/consents/email", {"status": "opted_in"}, token=self.token)

        # Scheduler tick 1 processes customer.created event and queues step 0
        Scheduler(self.db, self.settings).tick_sync()
        _, msgs1, _ = self.request("GET", "/messages", token=self.token)
        assert isinstance(msgs1, dict)
        self.assertEqual(len(msgs1["data"]), 1)

        # Step 1 is due in 10 minutes; make it due now (simulating time passing across worker restart)
        with self.db.transaction() as conn:
            conn.execute("UPDATE sequence_enrollments SET next_run_at = ?", (utcnow_text(),))
        Scheduler(self.db, self.settings).tick_sync()

        _, msgs2, _ = self.request("GET", "/messages", token=self.token)
        assert isinstance(msgs2, dict)
        self.assertEqual(len(msgs2["data"]), 2)

        _, seq_after, _ = self.request("GET", f"/sequences/{seq['id']}", token=self.token)
        assert isinstance(seq_after, dict)
        self.assertEqual(seq_after["enrollments"][0]["status"], "completed")

    def test_webhook_bad_signature_replay_ten_times_and_out_of_order(self) -> None:
        tpl_id = self._create_template("Promo", "Hello {{first_name}}")
        _, cust, _ = self.request(
            "POST",
            "/customers",
            {"email": "hook@example.com", "first_name": "Hook", "last_name": "User"},
            token=self.token,
        )
        assert isinstance(cust, dict)
        self.request("PUT", f"/customers/{cust['id']}/consents/email", {"status": "opted_in"}, token=self.token)
        _, seg, _ = self.request(
            "POST",
            "/segments",
            {"name": "HookSeg", "rules": {"field": "email", "operator": "eq", "value": "hook@example.com"}},
            token=self.token,
        )
        assert isinstance(seg, dict)
        _, camp, _ = self.request(
            "POST",
            "/campaigns",
            {
                "name": "HookCamp",
                "channel": "email",
                "include_segment_ids": [seg["id"]],
                "variants": [{"name": "A", "template_id": tpl_id, "traffic_pct": 100}],
            },
            token=self.token,
        )
        assert isinstance(camp, dict)
        self.request("POST", f"/campaigns/{camp['id']}/launch", {}, token=self.token)
        engine = SendEngine(
            self.db,
            self.settings,
            providers={"email": MockEmailProvider(latency_ms=0.0), "sms": MockSmsProvider(), "push": MockPushProvider()},
        )
        asyncio.run(engine.process_once())

        _, msgs, _ = self.request("GET", f"/messages?campaign_id={camp['id']}", token=self.token)
        assert isinstance(msgs, dict)
        msg_id = msgs["data"][0]["id"]

        # 1. Invalid HMAC signature rejected with 401
        raw_bad, _ = build_signed_webhook_event(
            "wrong-secret",
            message_id=msg_id,
            event_type="delivered",
            event_id="evt-bad-1",
        )
        status, _, _ = self.request(
            "POST",
            "/webhooks/events",
            raw=raw_bad,
            headers={"X-Webhook-Signature": "sha256=deadbeef"},
        )
        self.assertEqual(status, 401)

        # 2. Out-of-order: 'opened' arrives BEFORE 'delivered' -> status becomes 'opened'
        base_url = f"http://127.0.0.1:{self.port}"
        res_open = dispatch_webhook_event(
            base_url,
            self.settings.webhook_secret,
            message_id=msg_id,
            event_type="opened",
            event_id="evt-open-1",
        )
        self.assertEqual(res_open["message_status"], "opened")

        res_deliv = dispatch_webhook_event(
            base_url,
            self.settings.webhook_secret,
            message_id=msg_id,
            event_type="delivered",
            event_id="evt-deliv-1",
        )
        # Status does NOT regress from opened back to delivered
        self.assertEqual(res_deliv["message_status"], "opened")

        # 3. Replay the exact same 'clicked' event 10 times -> identical state as once
        for i in range(10):
            res_click = dispatch_webhook_event(
                base_url,
                self.settings.webhook_secret,
                message_id=msg_id,
                event_type="clicked",
                event_id="evt-click-replay",
            )
            self.assertEqual(res_click["applied"], i == 0)

        _, msg_after, _ = self.request("GET", f"/messages/{msg_id}", token=self.token)
        assert isinstance(msg_after, dict)
        self.assertEqual(msg_after["status"], "clicked")

        _, events_list, _ = self.request("GET", f"/messages/{msg_id}/events", token=self.token)
        assert isinstance(events_list, dict)
        self.assertEqual(len(events_list["data"]), 3)  # opened, delivered, clicked (once)

        # 4. Unsubscribed webhook updates both message flag and customer consent
        dispatch_webhook_event(
            base_url,
            self.settings.webhook_secret,
            message_id=msg_id,
            event_type="unsubscribed",
            event_id="evt-unsub-1",
        )
        _, msg_unsub, _ = self.request("GET", f"/messages/{msg_id}", token=self.token)
        assert isinstance(msg_unsub, dict)
        self.assertTrue(msg_unsub["unsubscribed"])
        _, cust_after, _ = self.request("GET", f"/customers/{cust['id']}", token=self.token)
        assert isinstance(cust_after, dict)
        self.assertEqual(cust_after["consents"][0]["status"], "opted_out")


if __name__ == "__main__":
    unittest.main()
