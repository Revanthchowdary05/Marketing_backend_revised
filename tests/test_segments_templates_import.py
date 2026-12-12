"""Milestone 3 tests: segment rule compiler, templates with versions/preview, CSV import & export."""

from __future__ import annotations

import time
import unittest

from app.core.errors import ValidationError
from app.segments.compiler import compile_segment_rules
from tests.support import ApiTestCase


class SegmentTemplateImportTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.token = self.register_and_login("m3-admin@example.com", role="admin")["access_token"]

    def test_compiler_whitelists_fields_and_prevents_sql_injection(self) -> None:
        with self.assertRaises(ValidationError):
            compile_segment_rules({"field": "1=1; DROP TABLE customers;--", "operator": "eq", "value": "x"})
        with self.assertRaises(ValidationError):
            compile_segment_rules({"field": "attr.bad-key!", "operator": "eq", "value": "x"})
        sql, params = compile_segment_rules(
            {
                "op": "AND",
                "conditions": [
                    {"field": "email", "operator": "contains", "value": "'; DROP TABLE customers;--"},
                    {"field": "attr.plan", "operator": "eq", "value": "gold"},
                ],
            }
        )
        self.assertNotIn("DROP TABLE", sql)
        self.assertIn("%'; DROP TABLE customers;--%", params)
        self.assertIn("$.plan", params)

    def test_segments_live_count_members_and_export(self) -> None:
        _, c1, _ = self.request(
            "POST",
            "/customers",
            {
                "email": "vip1@example.com",
                "first_name": "Vip",
                "last_name": "One",
                "attributes": {"plan": "pro", "score": 90},
                "tags": ["vip"],
            },
            token=self.token,
        )
        assert isinstance(c1, dict)
        self.request("PUT", f"/customers/{c1['id']}/consents/email", {"status": "opted_in"}, token=self.token)
        self.request(
            "POST",
            "/customers",
            {
                "email": "free1@example.com",
                "first_name": "Free",
                "last_name": "User",
                "attributes": {"plan": "free"},
                "tags": ["trial"],
            },
            token=self.token,
        )

        status, seg, _ = self.request(
            "POST",
            "/segments",
            {
                "name": "VIP Pro Opted-In",
                "rules": {
                    "op": "AND",
                    "conditions": [
                        {"field": "tag", "operator": "eq", "value": "vip"},
                        {"field": "attr.plan", "operator": "eq", "value": "pro"},
                        {"field": "consent.email", "operator": "eq", "value": "opted_in"},
                    ],
                },
            },
            token=self.token,
        )
        self.assertEqual(status, 201)
        assert isinstance(seg, dict)
        self.assertEqual(seg["member_count"], 1)

        status, members, _ = self.request("GET", f"/segments/{seg['id']}/members", token=self.token)
        self.assertEqual(status, 200)
        assert isinstance(members, dict)
        self.assertEqual(len(members["data"]), 1)
        self.assertEqual(members["data"][0]["email"], "vip1@example.com")

        status, csv_bytes, headers = self.request("GET", f"/segments/{seg['id']}/export", token=self.token)
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers.get("Content-Type", ""))
        assert isinstance(csv_bytes, bytes)
        text = csv_bytes.decode("utf-8")
        self.assertIn("vip1@example.com", text)
        self.assertNotIn("free1@example.com", text)

    def test_templates_versions_and_safe_preview(self) -> None:
        _, cust, _ = self.request(
            "POST",
            "/customers",
            {
                "email": "grace@example.com",
                "first_name": "Grace",
                "last_name": "Hopper",
                "attributes": {"tier": "platinum"},
            },
            token=self.token,
        )
        assert isinstance(cust, dict)

        status, tpl, _ = self.request(
            "POST",
            "/templates",
            {
                "name": "Welcome",
                "channel": "email",
                "subject": "Hi {{first_name}}",
                "body": "Welcome {{first_name}} ({{attr.tier}}) {{missing_var}}",
            },
            token=self.token,
        )
        self.assertEqual(status, 201)
        assert isinstance(tpl, dict)
        self.assertEqual(tpl["current_version"], 1)

        status, updated, _ = self.request(
            "PATCH",
            f"/templates/{tpl['id']}",
            {"body": "Hello {{first_name}} {{last_name}}!"},
            token=self.token,
        )
        self.assertEqual(status, 200)
        assert isinstance(updated, dict)
        self.assertEqual(updated["current_version"], 2)
        self.assertEqual(len(updated["versions"]), 2)

        status, preview_v1, _ = self.request(
            "POST",
            f"/templates/{tpl['id']}/preview",
            {"customer_id": cust["id"], "version": 1},
            token=self.token,
        )
        self.assertEqual(status, 200)
        assert isinstance(preview_v1, dict)
        self.assertEqual(preview_v1["subject"], "Hi Grace")
        self.assertEqual(preview_v1["body"], "Welcome Grace (platinum) ")
        self.assertEqual(preview_v1["missing_variables"], ["missing_var"])

        status, strict_err, _ = self.request(
            "POST",
            f"/templates/{tpl['id']}/preview",
            {"customer_id": cust["id"], "version": 1, "strict": True},
            token=self.token,
        )
        self.assertEqual(status, 422)

    def test_csv_import_validation_duplicates_and_error_report(self) -> None:
        self.request(
            "POST",
            "/customers",
            {"email": "existing@example.com", "first_name": "Ex", "last_name": "Isting"},
            token=self.token,
        )
        csv_text = (
            "email,first_name,last_name,phone,attributes,tags\n"
            "new1@example.com,Alice,Smith,+15550001,\"{\"\"plan\"\":\"\"gold\"\"}\",vip|early\n"
            "bad-email,Bob,Jones,,,\n"
            "new1@example.com,Dup,InFile,,,\n"
            "existing@example.com,Dup,InDb,,,\n"
            "new2@example.com,Carol,White,,,\n"
        )
        status, job, _ = self.request(
            "POST",
            "/customers/import",
            raw=csv_text.encode("utf-8"),
            content_type="text/csv",
            token=self.token,
        )
        self.assertEqual(status, 202)
        assert isinstance(job, dict)
        job_id = job["id"]

        for _ in range(50):
            _, current, _ = self.request("GET", f"/jobs/imports/{job_id}", token=self.token)
            assert isinstance(current, dict)
            if current["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)

        self.assertEqual(current["status"], "completed")
        self.assertEqual(current["total_rows"], 5)
        self.assertEqual(current["ok_rows"], 2)
        self.assertEqual(current["error_rows"], 3)
        self.assertTrue(current["has_error_file"])

        status, err_bytes, headers = self.request("GET", f"/jobs/imports/{job_id}/errors", token=self.token)
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers.get("Content-Type", ""))
        assert isinstance(err_bytes, bytes)
        err_text = err_bytes.decode("utf-8")
        self.assertIn("bad-email", err_text)
        self.assertIn("duplicate email within CSV file", err_text)
        self.assertIn("duplicate email already exists in database", err_text)


if __name__ == "__main__":
    unittest.main()
