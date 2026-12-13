"""End-to-end 7-step demonstration script (Section 12 of project guide)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import Settings
from app.core.http import serve
from app.core.logging import setup_logging
from app.factory import build_app
from app.providers.webhook_simulator import dispatch_webhook_event


def _req(
    base_url: str,
    method: str,
    path: str,
    body: dict | None = None,
    *,
    token: str | None = None,
    raw: bytes | None = None,
    content_type: str = "application/json",
) -> tuple[int, object]:
    data = raw if raw is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            return resp.status, (json.loads(payload) if payload and "json" in ctype else payload.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        return exc.status, json.loads(payload) if payload else {}


def main() -> None:
    setup_logging("WARNING")
    tmp = tempfile.TemporaryDirectory()
    db_path = str(Path(tmp.name) / "demo.db")
    settings = Settings(
        database_path=db_path,
        host="127.0.0.1",
        port=0,
        token_secret="demo-secret",
        webhook_secret="demo-webhook-secret",
        access_ttl_seconds=900,
        refresh_ttl_seconds=3600,
        log_level="WARNING",
        data_dir=tmp.name,
        login_rate_per_minute=100,
        send_batch_size=2,
        send_concurrency=2,
        email_per_second=50,
        sms_per_second=50,
        push_per_second=50,
        max_send_attempts=3,
        stale_lock_seconds=2,
        heartbeat_stale_seconds=15,
        min_ab_sample=2,
        root_dir=str(ROOT),
    )
    app, _db = build_app(settings)
    httpd = serve(app, "127.0.0.1", 0)
    port = httpd.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    httpd.wait_ready()

    try:
        # 1. Register and log in as admin, create a viewer, and show a rejected write
        _, admin = _req(base_url, "POST", "/auth/register", {"email": "admin@demo.test", "password": "Password123!", "role": "admin"})
        assert isinstance(admin, dict)
        admin_tok = admin["access_token"]
        _req(base_url, "POST", "/users", {"email": "viewer@demo.test", "password": "Password123!", "role": "viewer"}, token=admin_tok)
        _, viewer = _req(base_url, "POST", "/auth/login", {"email": "viewer@demo.test", "password": "Password123!"})
        assert isinstance(viewer, dict)
        rej_status, _ = _req(base_url, "POST", "/customers", {"email": "nope@demo.test", "first_name": "N", "last_name": "O"}, token=viewer["access_token"])
        print(f"1. Viewer write rejected with HTTP {rej_status}")

        # 2. Create customers, import CSV with bad rows, download error report
        csv_data = (
            "email,first_name,last_name,phone,attributes,tags\n"
            "alice@demo.test,Alice,One,+15550001,{\"plan\":\"pro\"},vip\n"
            "bad-email,Bob,Bad,,,\n"
            "carol@demo.test,Carol,Two,+15550002,{\"plan\":\"pro\"},vip\n"
            "dave@demo.test,Dave,Three,+15550003,{\"plan\":\"pro\"},vip\n"
            "erin@demo.test,Erin,Four,+15550004,{\"plan\":\"pro\"},vip\n"
        ).encode("utf-8")
        _, job = _req(base_url, "POST", "/customers/import", raw=csv_data, content_type="text/csv", token=admin_tok)
        assert isinstance(job, dict)
        for _ in range(40):
            _, job_state = _req(base_url, "GET", f"/jobs/imports/{job['id']}", token=admin_tok)
            assert isinstance(job_state, dict)
            if job_state["status"] == "completed":
                break
            time.sleep(0.05)
        _, err_csv = _req(base_url, "GET", f"/jobs/imports/{job['id']}/errors", token=admin_tok)
        print(f"2. Import completed: ok={job_state['ok_rows']} errors={job_state['error_rows']} error_csv_len={len(str(err_csv))}")

        _, custs = _req(base_url, "GET", "/customers?limit=10", token=admin_tok)
        assert isinstance(custs, dict)
        for c in custs["data"]:
            _req(base_url, "PUT", f"/customers/{c['id']}/consents/email", {"status": "opted_in"}, token=admin_tok)

        # 3. Build segment and template, preview template
        _, seg = _req(base_url, "POST", "/segments", {"name": "VIP Demo", "rules": {"field": "tag", "operator": "eq", "value": "vip"}}, token=admin_tok)
        _, tpl = _req(base_url, "POST", "/templates", {"name": "Demo Offer", "channel": "email", "subject": "Hi {{first_name}}", "body": "Plan: {{attr.plan}}"}, token=admin_tok)
        assert isinstance(seg, dict) and isinstance(tpl, dict)
        _, prev = _req(base_url, "POST", f"/templates/{tpl['id']}/preview", {"customer_id": custs["data"][0]["id"]}, token=admin_tok)
        assert isinstance(prev, dict)
        print(f"3. Segment members={seg['member_count']}, Preview body='{prev['body']}'")

        # 4. Create campaign, launch, edit segment, verify audience unchanged
        _, camp = _req(
            base_url,
            "POST",
            "/campaigns",
            {
                "name": "Demo Launch",
                "channel": "email",
                "include_segment_ids": [seg["id"]],
                "variants": [
                    {"name": "A", "template_id": tpl["id"], "traffic_pct": 50},
                    {"name": "B", "template_id": tpl["id"], "traffic_pct": 50},
                ],
            },
            token=admin_tok,
        )
        assert isinstance(camp, dict)
        _, launched = _req(base_url, "POST", f"/campaigns/{camp['id']}/launch", {}, token=admin_tok)
        assert isinstance(launched, dict)
        _req(base_url, "PATCH", f"/segments/{seg['id']}", {"rules": {"field": "email", "operator": "eq", "value": "nobody@demo.test"}}, token=admin_tok)
        _, aud = _req(base_url, "GET", f"/campaigns/{camp['id']}/audience", token=admin_tok)
        assert isinstance(aud, dict)
        print(f"4. Launched audience={launched['audience_count']}, after segment edit={len(aud['data'])}")

        # 5. Start worker, kill mid-run, restart, verify all messages delivered with no duplicates
        env = dict(os.environ)
        env.update(
            {
                "DATABASE_PATH": db_path,
                "DATA_DIR": tmp.name,
                "SEND_BATCH_SIZE": "2",
                "STALE_LOCK_SECONDS": "1",
                "LOG_LEVEL": "WARNING",
            }
        )
        w1 = subprocess.Popen([sys.executable, "-m", "app.workers.run"], cwd=str(ROOT), env=env)
        time.sleep(0.5)
        w1.kill()
        w1.wait(timeout=5)
        w2 = subprocess.Popen([sys.executable, "-m", "app.workers.run"], cwd=str(ROOT), env=env)
        try:
            for _ in range(40):
                _, c_state = _req(base_url, "GET", f"/campaigns/{camp['id']}", token=admin_tok)
                if isinstance(c_state, dict) and c_state["status"] == "completed":
                    break
                time.sleep(0.1)
        finally:
            w2.terminate()
            w2.wait(timeout=5)
        _, msgs = _req(base_url, "GET", f"/messages?campaign_id={camp['id']}", token=admin_tok)
        assert isinstance(msgs, dict)
        print(f"5. After worker kill & restart: sent={sum(1 for m in msgs['data'] if m['status'] == 'sent')}/{len(msgs['data'])}")

        # 6. Fire webhook simulator and replay one event 10 times
        for m in msgs["data"]:
            dispatch_webhook_event(base_url, settings.webhook_secret, message_id=m["id"], event_type="delivered")
        first_msg = msgs["data"][0]["id"]
        for i in range(10):
            res = dispatch_webhook_event(base_url, settings.webhook_secret, message_id=first_msg, event_type="clicked", event_id="demo-click-1")
        _, evts = _req(base_url, "GET", f"/messages/{first_msg}/events", token=admin_tok)
        assert isinstance(evts, dict)
        print(f"6. Replayed click event 10x -> recorded events={len(evts['data'])}, last applied={res['applied']}")

        # 7. Show analytics & A/B result
        _, metrics = _req(base_url, "GET", f"/analytics/campaigns/{camp['id']}", token=admin_tok)
        _, ab = _req(base_url, "GET", f"/analytics/campaigns/{camp['id']}/ab", token=admin_tok)
        assert isinstance(metrics, dict) and isinstance(ab, dict)
        print(f"7. Analytics rates={metrics['rates']}, A/B winner={ab['winner']} ({ab['reason']})")
    finally:
        httpd.shutdown()
        httpd.server_close()
        tmp.cleanup()


if __name__ == "__main__":
    main()
