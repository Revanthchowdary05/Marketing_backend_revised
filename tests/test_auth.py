"""Auth, token rotation, API keys, RBAC, audit logs, and rate limiting."""

from __future__ import annotations

import unittest

from app.core.http import serve
from app.factory import build_app
from tests.support import ApiTestCase


class AuthTests(ApiTestCase):
    def test_register_login_refresh_rotation_and_logout(self) -> None:
        reg = self.register_and_login("first-admin@example.com", "AdminPass123!", role="admin")
        self.assertEqual(reg["user"]["role"], "admin")
        access = reg["access_token"]
        refresh1 = reg["refresh_token"]

        status, me, _ = self.request("GET", "/auth/me", token=access)
        self.assertEqual(status, 200)
        assert isinstance(me, dict)
        self.assertEqual(me["email"], "first-admin@example.com")

        # Cannot self-register as elevated role once users exist
        status, denied, _ = self.request(
            "POST",
            "/auth/register",
            {"email": "sneaky@example.com", "password": "Password123!", "role": "admin"},
        )
        self.assertEqual(status, 403)

        # Refresh rotates token
        status, rotated, _ = self.request("POST", "/auth/refresh", {"refresh_token": refresh1})
        self.assertEqual(status, 200)
        assert isinstance(rotated, dict)
        refresh2 = rotated["refresh_token"]
        self.assertNotEqual(refresh1, refresh2)

        # Replaying old refresh token fails
        status, replay, _ = self.request("POST", "/auth/refresh", {"refresh_token": refresh1})
        self.assertEqual(status, 401)

        # Logout revokes refresh2
        status, out, _ = self.request("POST", "/auth/logout", {"refresh_token": refresh2})
        self.assertEqual(status, 200)
        status, after_logout, _ = self.request("POST", "/auth/refresh", {"refresh_token": refresh2})
        self.assertEqual(status, 401)

    def test_api_key_auth_and_revocation(self) -> None:
        admin = self.register_and_login("apikey-admin@example.com", role="admin")
        status, created_key, _ = self.request(
            "POST",
            "/api-keys",
            {"name": "ci-sync"},
            token=admin["access_token"],
        )
        self.assertEqual(status, 201)
        assert isinstance(created_key, dict)
        raw_key = created_key["api_key"]
        self.assertTrue(raw_key.startswith("mk_"))

        status, customers_list, _ = self.request(
            "GET",
            "/customers",
            headers={"X-API-Key": raw_key},
        )
        self.assertEqual(status, 200)

        status, revoked, _ = self.request(
            "DELETE",
            f"/api-keys/{created_key['id']}",
            token=admin["access_token"],
        )
        self.assertEqual(status, 200)

        status, unauth, _ = self.request(
            "GET",
            "/customers",
            headers={"X-API-Key": raw_key},
        )
        self.assertEqual(status, 401)

    def test_rbac_matrix_and_viewer_cannot_modify(self) -> None:
        admin = self.register_and_login("rbac-admin@example.com", role="admin")
        admin_tok = admin["access_token"]
        manager = self.register_and_login("rbac-manager@example.com", role="manager", admin_token=admin_tok)
        marketer = self.register_and_login("rbac-marketer@example.com", role="marketer", admin_token=admin_tok)
        viewer = self.register_and_login("rbac-viewer@example.com", role="viewer", admin_token=admin_tok)

        # Unauthenticated calls return 401
        for method, path in [
            ("GET", "/customers"),
            ("POST", "/customers"),
            ("GET", "/users"),
            ("GET", "/audit-logs"),
        ]:
            status, _, _ = self.request(method, path, {"email": "x@example.com"} if method == "POST" else None)
            self.assertEqual(status, 401, f"{method} {path} should require auth")

        # Marketer creates a customer
        status, cust, _ = self.request(
            "POST",
            "/customers",
            {"email": "target@example.com", "first_name": "T", "last_name": "U", "tags": ["t1"]},
            token=marketer["access_token"],
        )
        self.assertEqual(status, 201)
        assert isinstance(cust, dict)
        cid = cust["id"]

        # Viewer can read customers
        status, _, _ = self.request("GET", "/customers", token=viewer["access_token"])
        self.assertEqual(status, 200)
        status, _, _ = self.request("GET", f"/customers/{cid}", token=viewer["access_token"])
        self.assertEqual(status, 200)

        # Viewer cannot modify any data -> 403 everywhere
        viewer_tok = viewer["access_token"]
        forbidden_for_viewer = [
            ("POST", "/customers", {"email": "v@example.com", "first_name": "V", "last_name": "W"}),
            ("PATCH", f"/customers/{cid}", {"first_name": "Changed"}),
            ("DELETE", f"/customers/{cid}", None),
            ("POST", f"/customers/{cid}/tags", {"name": "hack"}),
            ("DELETE", f"/customers/{cid}/tags/t1", None),
            ("PUT", f"/customers/{cid}/consents/email", {"status": "opted_in"}),
            ("POST", "/users", {"email": "new@example.com", "password": "Password123!", "role": "viewer"}),
            ("PATCH", f"/users/{viewer['user']['id']}/role", {"role": "admin"}),
            ("POST", "/api-keys", {"name": "viewer-key"}),
            ("GET", "/audit-logs", None),
        ]
        for method, path, payload in forbidden_for_viewer:
            status, body, _ = self.request(method, path, payload, token=viewer_tok)
            self.assertEqual(status, 403, f"viewer {method} {path} returned {status}: {body}")

        # Manager can view audit logs and users, but cannot create users (admin-only)
        status, _, _ = self.request("GET", "/users", token=manager["access_token"])
        self.assertEqual(status, 200)
        status, _, _ = self.request("GET", "/audit-logs", token=manager["access_token"])
        self.assertEqual(status, 200)
        status, _, _ = self.request(
            "POST",
            "/users",
            {"email": "m@example.com", "password": "Password123!", "role": "viewer"},
            token=manager["access_token"],
        )
        self.assertEqual(status, 403)

    def test_audit_log_records_customer_create_update_delete(self) -> None:
        admin = self.register_and_login("audit-admin@example.com", role="admin")
        tok = admin["access_token"]
        status, cust, _ = self.request(
            "POST",
            "/customers",
            {"email": "audited@example.com", "first_name": "Au", "last_name": "Dit"},
            token=tok,
        )
        self.assertEqual(status, 201)
        assert isinstance(cust, dict)
        cid = cust["id"]
        status, _, _ = self.request("PATCH", f"/customers/{cid}", {"first_name": "Updated"}, token=tok)
        self.assertEqual(status, 200)
        status, _, _ = self.request("DELETE", f"/customers/{cid}", token=tok)
        self.assertEqual(status, 200)

        status, logs_body, _ = self.request("GET", f"/audit-logs?target_type=customer&target_id={cid}", token=tok)
        self.assertEqual(status, 200)
        assert isinstance(logs_body, dict)
        actions = {entry["action"] for entry in logs_body["data"]}
        self.assertEqual(actions, {"customer.created", "customer.updated", "customer.deleted"})
        for entry in logs_body["data"]:
            self.assertEqual(entry["actor_id"], admin["user"]["id"])

    def test_login_rate_limit(self) -> None:
        # Rebuild server with tight rate limit of 2 per minute
        self.httpd.shutdown()
        self.httpd.server_close()
        from dataclasses import replace

        tight_settings = replace(self.settings, login_rate_per_minute=2)
        app, self.db = build_app(tight_settings)
        self.httpd = serve(app, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        import threading

        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

        self.register_and_login("rate@example.com", "Password123!", role="admin")
        s1, _, _ = self.request("POST", "/auth/login", {"email": "rate@example.com", "password": "wrong"})
        s2, _, _ = self.request("POST", "/auth/login", {"email": "rate@example.com", "password": "wrong"})
        s3, body3, _ = self.request("POST", "/auth/login", {"email": "rate@example.com", "password": "wrong"})
        self.assertEqual(s1, 401)
        self.assertEqual(s2, 401)
        self.assertEqual(s3, 429)
        assert isinstance(body3, dict)
        self.assertEqual(body3["error"]["code"], "rate_limited")


if __name__ == "__main__":
    unittest.main()
