"""Milestone 6 tests: task CRUD, subtasks, dependency cycles, blocking, templates, workload, overdue alerts."""

from __future__ import annotations

import unittest

from app.core.clock import add_days
from app.workers.scheduler import Scheduler
from tests.support import ApiTestCase


class TaskTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        admin = self.register_and_login("m6-admin@example.com", role="admin")
        self.token = admin["access_token"]
        self.user_id = admin["user"]["id"]

    def test_dependency_cycle_rejection_and_blocked_completion(self) -> None:
        _, t1, _ = self.request("POST", "/tasks", {"title": "Write copy", "assignee_id": self.user_id}, token=self.token)
        _, t2, _ = self.request("POST", "/tasks", {"title": "Review copy", "assignee_id": self.user_id}, token=self.token)
        _, t3, _ = self.request("POST", "/tasks", {"title": "Launch send", "assignee_id": self.user_id}, token=self.token)
        assert isinstance(t1, dict) and isinstance(t2, dict) and isinstance(t3, dict)

        # t2 depends on t1; t3 depends on t2
        s, _, _ = self.request("POST", f"/tasks/{t2['id']}/dependencies", {"depends_on_id": t1["id"]}, token=self.token)
        self.assertEqual(s, 200)
        s, _, _ = self.request("POST", f"/tasks/{t3['id']}/dependencies", {"depends_on_id": t2["id"]}, token=self.token)
        self.assertEqual(s, 200)

        # Adding t1 -> t3 creates a 3-node cycle -> 409
        s, cycle_err, _ = self.request(
            "POST", f"/tasks/{t1['id']}/dependencies", {"depends_on_id": t3["id"]}, token=self.token
        )
        self.assertEqual(s, 409)
        assert isinstance(cycle_err, dict)
        self.assertEqual(cycle_err["error"]["code"], "conflict")

        # Self dependency -> 409
        s, _, _ = self.request("POST", f"/tasks/{t1['id']}/dependencies", {"depends_on_id": t1["id"]}, token=self.token)
        self.assertEqual(s, 409)

        # t2 cannot move to done while t1 is todo
        s, blocked, _ = self.request("PATCH", f"/tasks/{t2['id']}", {"status": "done"}, token=self.token)
        self.assertEqual(s, 409)

        # Complete t1, then t2 can complete
        s, _, _ = self.request("PATCH", f"/tasks/{t1['id']}", {"status": "done"}, token=self.token)
        self.assertEqual(s, 200)
        s, t2_done, _ = self.request("PATCH", f"/tasks/{t2['id']}", {"status": "done"}, token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(t2_done, dict)
        self.assertEqual(t2_done["status"], "done")

        # Comments and append-only activity log
        self.request("POST", f"/tasks/{t2['id']}/comments", {"body": "Looks great"}, token=self.token)
        s, act, _ = self.request("GET", f"/tasks/{t2['id']}/activity", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(act, dict)
        fields = [item["field"] for item in act["data"]]
        self.assertIn("dependency_added", fields)
        self.assertIn("status", fields)
        self.assertIn("comment", fields)

    def test_template_instantiation_creates_linked_set_in_one_request(self) -> None:
        s, tpl, _ = self.request(
            "POST",
            "/task-templates",
            {
                "name": "Campaign Launch Checklist",
                "description": "Standard pre-launch workflow",
                "items": [
                    {"key": "brief", "title": "Draft Brief", "priority": "high", "due_offset_days": -3},
                    {
                        "key": "qa",
                        "title": "QA Emails",
                        "priority": "high",
                        "due_offset_days": -1,
                        "depends_on_keys": ["brief"],
                    },
                    {
                        "key": "qa_links",
                        "title": "Check UTM Links",
                        "priority": "medium",
                        "due_offset_days": -1,
                        "parent_key": "qa",
                    },
                    {
                        "key": "go_live",
                        "title": "Press Launch",
                        "priority": "urgent",
                        "due_offset_days": 0,
                        "depends_on_keys": ["qa"],
                    },
                ],
            },
            token=self.token,
        )
        self.assertEqual(s, 201)
        assert isinstance(tpl, dict)

        s, inst, _ = self.request(
            "POST",
            f"/task-templates/{tpl['id']}/instantiate",
            {"anchor_date": "2026-12-20T12:00:00Z", "assignee_id": self.user_id},
            token=self.token,
        )
        self.assertEqual(s, 201)
        assert isinstance(inst, dict)
        tasks = inst["tasks"]
        self.assertEqual(len(tasks), 4)

        by_title = {t["title"]: t for t in tasks}
        self.assertTrue(by_title["Draft Brief"]["due_date"].startswith("2026-12-17"))
        self.assertTrue(by_title["Press Launch"]["due_date"].startswith("2026-12-20"))
        self.assertEqual(by_title["Check UTM Links"]["parent_task_id"], by_title["QA Emails"]["id"])
        self.assertEqual(by_title["QA Emails"]["dependencies"][0]["depends_on_id"], by_title["Draft Brief"]["id"])
        self.assertEqual(by_title["Press Launch"]["dependencies"][0]["depends_on_id"], by_title["QA Emails"]["id"])

    def test_workload_and_idempotent_overdue_notifications(self) -> None:
        past_due = add_days(-2)
        self.request(
            "POST",
            "/tasks",
            {"title": "Overdue Task", "assignee_id": self.user_id, "due_date": past_due, "status": "in_progress"},
            token=self.token,
        )
        self.request(
            "POST",
            "/tasks",
            {"title": "Finished Task", "assignee_id": self.user_id, "due_date": past_due, "status": "done"},
            token=self.token,
        )

        scheduler = Scheduler(self.db, self.settings)
        first_run = scheduler.tick_sync()
        second_run = scheduler.tick_sync()
        self.assertEqual(first_run["overdue_alerts"], 1)
        self.assertEqual(second_run["overdue_alerts"], 0)

        s, notifs, _ = self.request("GET", "/notifications", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(notifs, dict)
        self.assertEqual(len(notifs["data"]), 1)
        nid = notifs["data"][0]["id"]
        s, read_res, _ = self.request("POST", f"/notifications/{nid}/read", {}, token=self.token)
        self.assertEqual(s, 200)

        s, workload, _ = self.request("GET", "/tasks/workload", token=self.token)
        self.assertEqual(s, 200)
        assert isinstance(workload, dict)
        counts = {(row["assignee_id"], row["status"]): row["task_count"] for row in workload["data"]}
        self.assertEqual(counts[(self.user_id, "in_progress")], 1)
        self.assertEqual(counts[(self.user_id, "done")], 1)


if __name__ == "__main__":
    unittest.main()
