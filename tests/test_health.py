"""Health, errors, and migrations."""

from __future__ import annotations

import unittest

from tests.support import ApiTestCase


class HealthTests(ApiTestCase):
    def test_health_ok(self) -> None:
        status, body, headers = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertIsInstance(body, dict)
        assert isinstance(body, dict)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["database"], "ok")
        self.assertTrue(headers.get("X-Request-Id"))

    def test_unknown_route(self) -> None:
        status, body, _headers = self.request("GET", "/missing")
        self.assertEqual(status, 404)
        assert isinstance(body, dict)
        self.assertEqual(body["error"]["code"], "not_found")
        self.assertTrue(body["error"]["request_id"])

    def test_bad_json(self) -> None:
        auth = self.register_and_login("health-admin@example.com", role="admin")
        status, body, _headers = self.request(
            "POST",
            "/customers",
            raw=b"{",
            content_type="application/json",
            token=auth["access_token"],
        )
        self.assertEqual(status, 400)
        assert isinstance(body, dict)
        self.assertEqual(body["error"]["code"], "bad_request")

    def test_migrations_recorded(self) -> None:
        with self.db.connection() as conn:
            versions = [row["version"] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]
        self.assertIn("001", versions)
        self.assertIn("002", versions)
        self.assertIn("003", versions)

    def test_docs_and_openapi(self) -> None:
        status, body, _headers = self.request("GET", "/openapi.json")
        self.assertEqual(status, 200)
        assert isinstance(body, dict)
        self.assertIn("/health", body["paths"])
        self.assertIn("/customers", body["paths"])
        self.assertIn("HTTPBearer", body["components"]["securitySchemes"])
        status, raw, headers = self.request("GET", "/docs")
        self.assertEqual(status, 200)
        assert isinstance(raw, bytes)
        self.assertIn(b"SwaggerUIBundle", raw)
        self.assertIn(b"/openapi.json", raw)
        self.assertIn("text/html", headers.get("Content-Type", ""))


if __name__ == "__main__":
    unittest.main()
