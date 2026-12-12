"""Milestone 8 tests: campaign metrics, A/B z-test, time-series gap fill, engagement score, reports, readiness."""

from __future__ import annotations

import json
import unittest

from app.core.clock import add_seconds, utcnow_text
from app.core.ids import new_id
from app.workers.scheduler import Scheduler
from tests.support import ApiTestCase


class AnalyticsTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.token = self.register_and_login("m8-admin@example.com", role="admin")["access_token"]

    def _seed_campaign_with_messages(self, count_a: int, click_a: int, count_b: int, click_b: int) -> tuple[str, str]:
        _, seg, _ = self.request(
            "POST",
            "/segments",
            {"name": f"Seg-{new_id()[:6]}", "rules": {"field": "email", "operator": "contains", "value": "@"}},
            token=self.token,
        )
        _, tpl, _ = self.request(
            "POST",
            "/templates",
            {"name": f"Tpl-{new_id()[:6]}", "channel": "email", "subject": "Hi", "body": "Body"},
            token=self.token,
        )
        assert isinstance(seg, dict) and isinstance(tpl, dict)
        _, camp, _ = self.request(
            "POST",
            "/campaigns",
            {
                "name": "AB Camp",
                "channel": "email",
                "include_segment_ids": [seg["id"]],
                "variants": [
                    {"name": "A", "template_id": tpl["id"], "traffic_pct": 50},
                    {"name": "B", "template_id": tpl["id"], "traffic_pct": 50},
                ],
            },
            token=self.token,
        )
        assert isinstance(camp, dict)
        camp_id = camp["id"]
        var_a = next(v["id"] for v in camp["variants"] if v["name"] == "A")
        var_b = next(v["id"] for v in camp["variants"] if v["name"] == "B")
        tpl_ver_id = camp["variants"][0]["template_version_id"]

        now = utcnow_text()
        t_hour0 = "2026-12-01T10:15:00.000000Z"
        t_hour2 = "2026-12-01T12:15:00.000000Z"
        total = count_a + count_b
        customers_rows = []
        msg_rows = []
        first_cust_id = ""
        for idx in range(total):
            cid = new_id()
            if idx == 0:
                first_cust_id = cid
            customers_rows.append((cid, f"ab{idx}_{camp_id[:4]}@example.com", "U", "T", None, "{}", now, now))
            is_a = idx < count_a
            vid = var_a if is_a else var_b
            local_idx = idx if is_a else (idx - count_a)
            clicks = click_a if is_a else click_b
            status = "clicked" if local_idx < clicks else "delivered"
            sent_at = t_hour0 if idx % 2 == 0 else t_hour2
            msg_rows.append((new_id(), camp_id, cid, vid, tpl_ver_id, "email", status, 1, sent_at, sent_at, now, now))

        with self.db.transaction() as conn:
            conn.executemany(
                """
                INSERT INTO customers (id, email, first_name, last_name, phone, attributes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                customers_rows,
            )
            conn.executemany(
                """
                INSERT INTO messages (
                    id, campaign_id, customer_id, variant_id, template_version_id,
                    channel, status, attempts, next_attempt_at, sent_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                msg_rows,
            )
        return camp_id, first_cust_id

    def test_metrics_ab_winner_timeseries_engagement_and_reports(self) -> None:
        # 1. Small sample -> inconclusive
        small_camp, _ = self._seed_campaign_with_messages(10, 8, 10, 1)
        s, ab_small, _ = self.request("GET", f"/analytics/campaigns/{small_camp}/ab", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(ab_small, dict)
        self.assertEqual(ab_small["winner"], "inconclusive")
        self.assertEqual(ab_small["reason"], "insufficient_sample")

        # 2. Sufficient sample (>= 30 in test settings) with clear difference -> winner B
        big_camp, first_cust = self._seed_campaign_with_messages(40, 4, 40, 28)
        s, metrics, _ = self.request("GET", f"/analytics/campaigns/{big_camp}", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(metrics, dict)
        self.assertEqual(metrics["counts"]["total_messages"], 80)
        self.assertEqual(metrics["counts"]["clicked_count"], 32)
        self.assertAlmostEqual(metrics["rates"]["delivery_rate"], 1.0)
        self.assertAlmostEqual(metrics["rates"]["click_rate"], 0.4)

        s, ab_win, _ = self.request("GET", f"/analytics/campaigns/{big_camp}/ab", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(ab_win, dict)
        self.assertEqual(ab_win["winner"], "B")
        self.assertLess(ab_win["p_value"], 0.05)

        # 3. Campaign comparison
        s, comp, _ = self.request("GET", f"/analytics/campaigns/compare?ids={small_camp},{big_camp}", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(comp, dict)
        self.assertEqual(len(comp["data"]), 2)

        # 4. Time series fills the empty 11:00 bucket between 10:00 and 12:00
        s, ts, _ = self.request("GET", f"/analytics/campaigns/{big_camp}/timeseries?interval=hour", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(ts, dict)
        buckets = {item["bucket"]: item for item in ts["series"]}
        self.assertIn("2026-12-01T11:00:00Z", buckets)
        self.assertEqual(buckets["2026-12-01T11:00:00Z"]["total"], 0)

        # 5. Customer engagement score
        s, eng, _ = self.request("GET", f"/analytics/customers/{first_cust}/engagement", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(eng, dict)
        self.assertGreater(eng["score"], 0)

        # 6. ProcessPoolExecutor async report generation & download
        s, rep_req, _ = self.request(
            "POST",
            "/analytics/reports",
            {"report_type": "campaign_summary", "params": {"campaign_id": big_camp}},
            token=self.token,
        )
        self.assertEqual(s, 202)
        assert isinstance(rep_req, dict)
        rep_id = rep_req["id"]

        Scheduler(self.db, self.settings).tick_sync()

        s, rep_done, _ = self.request("GET", f"/analytics/reports/{rep_id}", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(rep_done, dict)
        self.assertEqual(rep_done["status"], "completed")

        s, downloaded, _ = self.request("GET", f"/analytics/reports/{rep_id}/download", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(downloaded, dict)
        self.assertEqual(downloaded["summary"]["total_messages"], 80)

    def test_readiness_checks_worker_heartbeat(self) -> None:
        # Initially no worker heartbeat -> 503 degraded
        s, body, _ = self.request("GET", "/ready")
        self.assertEqual(s, 503)
        assert isinstance(body, dict)
        self.assertEqual(body["worker"], "missing")

        # Scheduler tick records heartbeat -> 200 ready
        Scheduler(self.db, self.settings).tick_sync()
        s, ready, _ = self.request("GET", "/ready")
        self.assertEqual(s, 200)
        assert isinstance(ready, dict)
        self.assertEqual(ready["status"], "ready")

        # Stale heartbeat -> 503 degraded
        with self.db.transaction() as conn:
            conn.execute("UPDATE worker_heartbeats SET last_seen_at = ?", (add_seconds(-120),))
        s, stale, _ = self.request("GET", "/ready")
        self.assertEqual(s, 503)
        assert isinstance(stale, dict)
        self.assertEqual(stale["worker"], "stale")


if __name__ == "__main__":
    unittest.main()
