"""Shared unittest helpers."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app.core.config import Settings
from app.core.http import serve
from app.core.logging import setup_logging
from app.factory import build_app


class HeaderMap(dict[str, str]):
    """Case-insensitive HTTP response header dictionary."""

    def get(self, key: str, default: str | None = None) -> str | None:  # type: ignore[override]
        low = key.lower()
        for k, v in self.items():
            if k.lower() == low:
                return v
        return default


class ApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        setup_logging("WARNING")
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(__file__).resolve().parents[1]
        self.settings = Settings(
            database_path=str(Path(self.tmp.name) / "test.db"),
            host="127.0.0.1",
            port=0,
            token_secret="test-secret",
            webhook_secret="test-webhook",
            access_ttl_seconds=900,
            refresh_ttl_seconds=86400,
            log_level="WARNING",
            data_dir=self.tmp.name,
            login_rate_per_minute=1000,
            send_batch_size=10,
            send_concurrency=4,
            email_per_second=1000,
            sms_per_second=1000,
            push_per_second=1000,
            max_send_attempts=3,
            stale_lock_seconds=30,
            heartbeat_stale_seconds=15,
            min_ab_sample=30,
            root_dir=str(root),
        )
        os.environ["TOKEN_SECRET"] = self.settings.token_secret
        os.environ["WEBHOOK_SECRET"] = self.settings.webhook_secret
        app, self.db = build_app(self.settings)
        self.httpd = serve(app, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.httpd.wait_ready()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        token: str | None = None,
        raw: bytes | None = None,
        content_type: str = "application/json",
        headers: dict[str, str] | None = None,
    ) -> tuple[int, object, dict[str, str]]:
        data = raw
        if data is None and body is not None:
            data = json.dumps(body).encode("utf-8")
        header_map = dict(headers or {})
        if token:
            header_map["Authorization"] = f"Bearer {token}"
        if data is not None and "Content-Type" not in header_map:
            header_map["Content-Type"] = content_type
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers=header_map,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                payload = response.read()
                parsed = json.loads(payload) if payload and "json" in response.headers.get("Content-Type", "") else payload
                return response.status, parsed, HeaderMap(response.headers)
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            content_type_header = exc.headers.get("Content-Type", "")
            parsed = json.loads(payload) if payload and "json" in content_type_header else payload
            return exc.status, parsed, HeaderMap(exc.headers)

    def register_and_login(
        self,
        email: str = "admin@example.com",
        password: str = "StrongPass123!",
        role: str | None = None,
        *,
        admin_token: str | None = None,
    ) -> dict:
        if admin_token:
            status, user, _ = self.request(
                "POST",
                "/users",
                {"email": email, "password": password, "role": role or "viewer"},
                token=admin_token,
            )
            self.assertEqual(status, 201, user)
            status, login_body, _ = self.request(
                "POST",
                "/auth/login",
                {"email": email, "password": password},
            )
            self.assertEqual(status, 200, login_body)
            assert isinstance(login_body, dict)
            return login_body
        payload: dict[str, object] = {"email": email, "password": password}
        if role is not None:
            payload["role"] = role
        status, body, _ = self.request("POST", "/auth/register", payload)
        self.assertEqual(status, 201, body)
        assert isinstance(body, dict)
        return body
