"""Customer CRUD, soft delete, pagination, tags, and consent."""

from __future__ import annotations

import unittest

from tests.support import ApiTestCase


class CustomerTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.token = self.register_and_login("marketer-admin@example.com", role="admin")["access_token"]

    def _customer(self, email: str = "ada@example.com", **extra: object) -> dict:
        payload = {
            "email": email,
            "first_name": "Ada",
            "last_name": "Lovelace",
            "phone": "+15551212",
            "attributes": {"city": "London", "plan": "gold"},
            "tags": ["vip", "newsletter"],
        }
        payload.update(extra)
        return payload

    def test_create_get_update_and_conflict(self) -> None:
        status, created, _headers = self.request("POST", "/customers", self._customer(), token=self.token)
        self.assertEqual(status, 201)
        assert isinstance(created, dict)
        self.assertEqual(created["email"], "ada@example.com")
        self.assertEqual(created["tags"], ["newsletter", "vip"])
        self.assertEqual(created["attributes"]["city"], "London")

        status, body, _headers = self.request("GET", f"/customers/{created['id']}", token=self.token)
        self.assertEqual(status, 200)
        assert isinstance(body, dict)
        self.assertEqual(body["id"], created["id"])

        status, conflict, _headers = self.request("POST", "/customers", self._customer(), token=self.token)
        self.assertEqual(status, 409)
        assert isinstance(conflict, dict)
        self.assertEqual(conflict["error"]["code"], "conflict")
        self.assertIn("email", conflict["error"]["message"])

        status, updated, _headers = self.request(
            "PATCH",
            f"/customers/{created['id']}",
            {"last_name": "Byron", "attributes": {"city": "Bath"}},
            token=self.token,
        )
        self.assertEqual(status, 200)
        assert isinstance(updated, dict)
        self.assertEqual(updated["last_name"], "Byron")
        self.assertEqual(updated["attributes"]["city"], "Bath")

    def test_soft_delete_hides_row_and_frees_email(self) -> None:
        status, created, _headers = self.request("POST", "/customers", self._customer("reuse@example.com"), token=self.token)
        self.assertEqual(status, 201)
        assert isinstance(created, dict)
        status, deleted, _headers = self.request("DELETE", f"/customers/{created['id']}", token=self.token)
        self.assertEqual(status, 200)
        status, missing, _headers = self.request("GET", f"/customers/{created['id']}", token=self.token)
        self.assertEqual(status, 404)
        status, again, _headers = self.request("POST", "/customers", self._customer("reuse@example.com"), token=self.token)
        self.assertEqual(status, 201)
        assert isinstance(again, dict)
        self.assertNotEqual(again["id"], created["id"])

    def test_validation(self) -> None:
        status, body, _headers = self.request(
            "POST",
            "/customers",
            {"email": "not-an-email", "first_name": "A", "last_name": "B"},
            token=self.token,
        )
        self.assertEqual(status, 422)
        assert isinstance(body, dict)
        self.assertEqual(body["error"]["code"], "validation_error")

    def test_tags_and_consent(self) -> None:
        status, created, _headers = self.request("POST", "/customers", self._customer("tagged@example.com", tags=[]), token=self.token)
        assert isinstance(created, dict)
        status, tagged, _headers = self.request("POST", f"/customers/{created['id']}/tags", {"name": "Launch"}, token=self.token)
        self.assertEqual(status, 200)
        assert isinstance(tagged, dict)
        self.assertEqual(tagged["tags"], ["launch"])
        status, consented, _headers = self.request(
            "PUT",
            f"/customers/{created['id']}/consents/email",
            {"status": "opted_in"},
            token=self.token,
        )
        self.assertEqual(status, 200)
        assert isinstance(consented, dict)
        self.assertEqual(consented["consents"][0]["status"], "opted_in")
        status, page, _headers = self.request(
            "GET",
            "/customers?tag=launch&consent_channel=email&consent_status=opted_in",
            token=self.token,
        )
        self.assertEqual(status, 200)
        assert isinstance(page, dict)
        self.assertEqual(len(page["data"]), 1)

    def test_keyset_pagination_is_stable(self) -> None:
        for index in range(5):
            self.request(
                "POST",
                "/customers",
                self._customer(f"user{index}@example.com", first_name=f"User{index}", last_name="Page"),
                token=self.token,
            )
        status, first, _headers = self.request("GET", "/customers?limit=2&sort=email&direction=asc", token=self.token)
        self.assertEqual(status, 200)
        assert isinstance(first, dict)
        self.assertEqual(len(first["data"]), 2)
        self.assertTrue(first["next_cursor"])
        status, second, _headers = self.request(
            "GET",
            f"/customers?limit=2&sort=email&direction=asc&cursor={first['next_cursor']}",
            token=self.token,
        )
        assert isinstance(second, dict)
        first_ids = {row["id"] for row in first["data"]}
        second_ids = {row["id"] for row in second["data"]}
        self.assertTrue(first_ids.isdisjoint(second_ids))
        self.assertEqual(second["data"][0]["email"] > first["data"][-1]["email"], True)


if __name__ == "__main__":
    unittest.main()
