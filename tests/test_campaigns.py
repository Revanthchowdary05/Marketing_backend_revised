"""Milestone 4 tests: campaigns, state machine, optimistic launch, rollback, snapshot immutability, clone."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app.core.errors import APIError
from app.services.campaigns import ALLOWED_TRANSITIONS, CampaignService
from tests.support import ApiTestCase


class CampaignTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.token = self.register_and_login("m4-admin@example.com", role="admin")["access_token"]

    def _seed_setup(self) -> tuple[str, str, str, list[str]]:
        c_ids: list[str] = []
        for idx in range(4):
            _, c, _ = self.request(
                "POST",
                "/customers",
                {
                    "email": f"aud{idx}@example.com",
                    "first_name": f"Aud{idx}",
                    "last_name": "User",
                    "tags": ["vip"] if idx < 3 else ["excluded"],
                },
                token=self.token,
            )
            assert isinstance(c, dict)
            c_ids.append(c["id"])
            # Customers 0 and 1 opted in to email; 2 opted out; 3 opted in but excluded by segment
            consent = "opted_in" if idx in (0, 1, 3) else "opted_out"
            self.request("PUT", f"/customers/{c['id']}/consents/email", {"status": consent}, token=self.token)

        _, inc_seg, _ = self.request(
            "POST",
            "/segments",
            {"name": "All Users", "rules": {"field": "email", "operator": "contains", "value": "aud"}},
            token=self.token,
        )
        assert isinstance(inc_seg, dict)
        _, exc_seg, _ = self.request(
            "POST",
            "/segments",
            {"name": "Excluded", "rules": {"field": "tag", "operator": "eq", "value": "excluded"}},
            token=self.token,
        )
        assert isinstance(exc_seg, dict)
        _, tpl, _ = self.request(
            "POST",
            "/templates",
            {"name": "Promo", "channel": "email", "subject": "Deal", "body": "Hi {{first_name}}"},
            token=self.token,
        )
        assert isinstance(tpl, dict)
        return inc_seg["id"], exc_seg["id"], tpl["id"], c_ids

    def test_snapshot_immutability_after_segment_edit(self) -> None:
        inc_id, exc_id, tpl_id, c_ids = self._seed_setup()
        status, camp, _ = self.request(
            "POST",
            "/campaigns",
            {
                "name": "Spring Sale",
                "channel": "email",
                "budget": 500.0,
                "include_segment_ids": [inc_id],
                "exclude_segment_ids": [exc_id],
                "variants": [
                    {"name": "A", "template_id": tpl_id, "traffic_pct": 50},
                    {"name": "B", "template_id": tpl_id, "traffic_pct": 50},
                ],
            },
            token=self.token,
        )
        self.assertEqual(status, 201)
        assert isinstance(camp, dict)

        status, launched, _ = self.request("POST", f"/campaigns/{camp['id']}/launch", {"version": 1}, token=self.token)
        self.assertEqual(status, 200)
        assert isinstance(launched, dict)
        self.assertEqual(launched["status"], "running")
        self.assertEqual(launched["audience_count"], 2)  # Only c_ids[0] and c_ids[1]

        _, aud_before, _ = self.request("GET", f"/campaigns/{camp['id']}/audience", token=self.token)
        assert isinstance(aud_before, dict)
        before_ids = {row["customer_id"] for row in aud_before["data"]}
        self.assertEqual(before_ids, {c_ids[0], c_ids[1]})

        # Add a brand new opted-in customer and change the segment rule to match everyone
        _, extra, _ = self.request(
            "POST",
            "/customers",
            {"email": "latecomer@example.com", "first_name": "Late", "last_name": "Comer"},
            token=self.token,
        )
        assert isinstance(extra, dict)
        self.request("PUT", f"/customers/{extra['id']}/consents/email", {"status": "opted_in"}, token=self.token)
        self.request(
            "PATCH",
            f"/segments/{inc_id}",
            {"rules": {"field": "email", "operator": "contains", "value": "@example.com"}},
            token=self.token,
        )

        # Campaign audience snapshot remains unchanged
        _, aud_after, _ = self.request("GET", f"/campaigns/{camp['id']}/audience", token=self.token)
        assert isinstance(aud_after, dict)
        after_ids = {row["customer_id"] for row in aud_after["data"]}
        self.assertEqual(after_ids, before_ids)

    def test_optimistic_locking_on_double_launch(self) -> None:
        inc_id, exc_id, tpl_id, _ = self._seed_setup()
        _, camp, _ = self.request(
            "POST",
            "/campaigns",
            {
                "name": "Race Launch",
                "channel": "email",
                "include_segment_ids": [inc_id],
                "exclude_segment_ids": [exc_id],
                "variants": [{"name": "A", "template_id": tpl_id, "traffic_pct": 100}],
            },
            token=self.token,
        )
        assert isinstance(camp, dict)
        s1, _, _ = self.request("POST", f"/campaigns/{camp['id']}/launch", {"version": 1}, token=self.token)
        s2, conflict, _ = self.request("POST", f"/campaigns/{camp['id']}/launch", {"version": 1}, token=self.token)
        self.assertEqual(s1, 200)
        self.assertEqual(s2, 409)
        assert isinstance(conflict, dict)
        self.assertEqual(conflict["error"]["code"], "conflict")

    def test_launch_rollback_on_failure(self) -> None:
        inc_id, exc_id, tpl_id, _ = self._seed_setup()
        _, camp, _ = self.request(
            "POST",
            "/campaigns",
            {
                "name": "Rollback Test",
                "channel": "email",
                "include_segment_ids": [inc_id],
                "exclude_segment_ids": [exc_id],
                "variants": [{"name": "A", "template_id": tpl_id, "traffic_pct": 100}],
            },
            token=self.token,
        )
        assert isinstance(camp, dict)

        service = CampaignService(self.db)
        with patch("app.services.campaigns.repo.insert_messages_batch", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                service.launch(camp["id"])

        reloaded = service.get(camp["id"])
        self.assertEqual(reloaded["status"], "draft")
        self.assertEqual(reloaded["version"], 1)
        self.assertEqual(reloaded["audience_count"], 0)
        with self.db.connection() as conn:
            msg_count = conn.execute(
                "SELECT COUNT(*) AS n FROM messages WHERE campaign_id = ?", (camp["id"],)
            ).fetchone()["n"]
        self.assertEqual(msg_count, 0)

    def test_all_legal_and_illegal_transitions_and_clone(self) -> None:
        inc_id, _, tpl_id, _ = self._seed_setup()
        service = CampaignService(self.db)

        # Verify illegal transitions raise 409 from every status
        for start_status, allowed in ALLOWED_TRANSITIONS.items():
            for target_status in ALLOWED_TRANSITIONS:
                if target_status in allowed:
                    continue
                _, camp, _ = self.request(
                    "POST",
                    "/campaigns",
                    {
                        "name": f"T-{start_status}-{target_status}",
                        "channel": "email",
                        "include_segment_ids": [inc_id],
                        "variants": [{"name": "A", "template_id": tpl_id, "traffic_pct": 100}],
                    },
                    token=self.token,
                )
                assert isinstance(camp, dict)
                with self.db.transaction() as conn:
                    conn.execute("UPDATE campaigns SET status = ? WHERE id = ?", (start_status, camp["id"]))
                with self.assertRaises(APIError) as ctx:
                    service.transition(camp["id"], target_status)
                self.assertEqual(ctx.exception.status, 409)

        # Legal flow via HTTP: draft -> running -> paused -> running -> cancelled -> clone
        _, c, _ = self.request(
            "POST",
            "/campaigns",
            {
                "name": "Flow Camp",
                "channel": "email",
                "include_segment_ids": [inc_id],
                "variants": [{"name": "A", "template_id": tpl_id, "traffic_pct": 100}],
            },
            token=self.token,
        )
        assert isinstance(c, dict)
        cid = c["id"]
        s, _, _ = self.request("POST", f"/campaigns/{cid}/launch", {}, token=self.token)
        self.assertEqual(s, 200)
        s, paused, _ = self.request("POST", f"/campaigns/{cid}/pause", {}, token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(paused, dict)
        self.assertEqual(paused["status"], "paused")
        s, resumed, _ = self.request("POST", f"/campaigns/{cid}/resume", {}, token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(resumed, dict)
        self.assertEqual(resumed["status"], "running")
        s, cancelled, _ = self.request("POST", f"/campaigns/{cid}/cancel", {}, token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(cancelled, dict)
        self.assertEqual(cancelled["status"], "cancelled")

        # Clone leaves audience/results behind and resets to draft
        s, cloned, _ = self.request("POST", f"/campaigns/{cid}/clone", {}, token=self.token)
        self.assertEqual(s, 201)
        assert isinstance(cloned, dict)
        self.assertEqual(cloned["name"], "Flow Camp (copy)")
        self.assertEqual(cloned["status"], "draft")
        self.assertEqual(cloned["version"], 1)
        self.assertEqual(cloned["parent_id"], cid)
        self.assertEqual(cloned["audience_count"], 0)
        self.assertEqual(len(cloned["variants"]), 1)


if __name__ == "__main__":
    unittest.main()
