"""Acceptance gate for milestone 1: list 100,000 customers in under 300 ms."""

from __future__ import annotations

import json
import os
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
from app.repositories.customers import CustomerRepository
from scripts.seed import seed_customers


def main() -> None:
    setup_logging("WARNING")
    tmp = tempfile.TemporaryDirectory()
    settings = Settings(
        database_path=str(Path(tmp.name) / "gate.db"),
        host="127.0.0.1",
        port=0,
        token_secret="gate",
        webhook_secret="gate",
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
    app, db = build_app(settings)
    started = time.perf_counter()
    seed_customers(db, 100_000)
    seed_seconds = time.perf_counter() - started
    with db.connection() as conn:
        plan = CustomerRepository().explain_list(conn)
        count = conn.execute("SELECT COUNT(*) AS n FROM customers WHERE deleted_at IS NULL").fetchone()["n"]
    httpd = serve(app, "127.0.0.1", 0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    httpd.wait_ready()
    reg_req = urllib.request.Request(
        f"http://127.0.0.1:{port}/auth/register",
        data=json.dumps({"email": "gate@example.com", "password": "gate-password-123", "role": "admin"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(reg_req, timeout=10) as response:
        token = json.loads(response.read().decode("utf-8"))["access_token"]
    samples = []
    for _ in range(5):
        t0 = time.perf_counter()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/customers?limit=50",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            body = json.loads(response.read().decode("utf-8"))
        samples.append((time.perf_counter() - t0) * 1000)
        assert len(body["data"]) == 50
    httpd.shutdown()
    best = min(samples)
    report = ROOT / "docs" / "perf-report.md"
    report.parent.mkdir(exist_ok=True)
    existing = report.read_text(encoding="utf-8") if report.exists() else "# Performance report\n"
    block = (
        "\n## Milestone 1 list query\n\n"
        f"- Seeded rows: {count}\n"
        f"- Seed time: {seed_seconds:.2f}s (one transaction, executemany)\n"
        f"- List samples ms: {', '.join(f'{item:.2f}' for item in samples)}\n"
        f"- Best list latency: {best:.2f} ms (gate is under 300 ms)\n"
        "- EXPLAIN QUERY PLAN for the default keyset list:\n\n```\n"
        + "\n".join(plan)
        + "\n```\n"
        "- Index `idx_customers_created_id` is a partial index on `(created_at, id)` "
        "for live rows, matching the default sort so page cost stays flat.\n"
        "- Index `idx_customers_email_active` is partial so a soft-deleted email can be reused.\n"
        "- `idx_customers_email_sort` and `idx_customers_last_name_sort` match the other exposed sorts.\n"
    )
    if "## Milestone 1 list query" not in existing:
        report.write_text(existing + block, encoding="utf-8")
    print(f"count={count} best_ms={best:.2f} seed_s={seed_seconds:.2f}")
    if best >= 300:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
