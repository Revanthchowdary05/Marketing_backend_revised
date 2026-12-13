"""Acceptance gate for milestone 3: 50,000-row CSV import runs while /health and /customers stay responsive."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import Settings
from app.core.http import serve
from app.core.logging import setup_logging
from app.factory import build_app


def _build_csv(rows: int) -> bytes:
    buf = io.StringIO()
    buf.write("email,first_name,last_name,phone,attributes,tags\n")
    for i in range(rows):
        buf.write(f"imp{i}@example.com,First{i},Last{i % 500},+1555{i:07d},,\n")
    return buf.getvalue().encode("utf-8")


def main() -> None:
    setup_logging("WARNING")
    tmp = tempfile.TemporaryDirectory()
    settings = Settings(
        database_path=str(Path(tmp.name) / "gate_m3.db"),
        host="127.0.0.1",
        port=0,
        token_secret="gate-m3",
        webhook_secret="gate-m3",
        access_ttl_seconds=900,
        refresh_ttl_seconds=3600,
        log_level="WARNING",
        data_dir=tmp.name,
        login_rate_per_minute=100,
        send_batch_size=10,
        send_concurrency=2,
        email_per_second=10,
        sms_per_second=10,
        push_per_second=10,
        max_send_attempts=3,
        stale_lock_seconds=30,
        heartbeat_stale_seconds=15,
        min_ab_sample=100,
        root_dir=str(ROOT),
    )
    app, _db = build_app(settings)
    httpd = serve(app, "127.0.0.1", 0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    httpd.wait_ready()

    reg_req = urllib.request.Request(
        f"http://127.0.0.1:{port}/auth/register",
        data=json.dumps({"email": "m3@example.com", "password": "gate-password-123", "role": "admin"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(reg_req, timeout=10) as resp:
        token = json.loads(resp.read().decode("utf-8"))["access_token"]

    csv_bytes = _build_csv(50_000)
    t_post = time.perf_counter()
    imp_req = urllib.request.Request(
        f"http://127.0.0.1:{port}/customers/import",
        data=csv_bytes,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "text/csv"},
        method="POST",
    )
    with urllib.request.urlopen(imp_req, timeout=30) as resp:
        assert resp.status == 202
        job = json.loads(resp.read().decode("utf-8"))
    post_ms = (time.perf_counter() - t_post) * 1000
    job_id = job["id"]

    health_ms: list[float] = []
    list_ms: list[float] = []
    final_job: dict = {}
    while True:
        t0 = time.perf_counter()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=10) as resp:
            assert resp.status == 200
        health_ms.append((time.perf_counter() - t0) * 1000)

        t1 = time.perf_counter()
        list_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/customers?limit=25",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(list_req, timeout=10) as resp:
            assert resp.status == 200
        list_ms.append((time.perf_counter() - t1) * 1000)

        job_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/jobs/imports/{job_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(job_req, timeout=10) as resp:
            final_job = json.loads(resp.read().decode("utf-8"))
        if final_job["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)

    httpd.shutdown()
    httpd.server_close()
    tmp.cleanup()

    assert final_job["status"] == "completed", final_job
    assert final_job["ok_rows"] == 50_000, final_job
    max_health = max(health_ms)
    max_list = max(list_ms)
    print(
        f"ok_rows={final_job['ok_rows']} post_202_ms={post_ms:.2f} "
        f"probes={len(health_ms)} max_health_ms={max_health:.2f} max_list_ms={max_list:.2f}"
    )
    assert max_health < 500 and max_list < 500


if __name__ == "__main__":
    main()
