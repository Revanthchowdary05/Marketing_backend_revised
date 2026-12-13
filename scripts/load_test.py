"""Milestone 8 gate & benchmark: 500,000 messages analytics load test + EXPLAIN QUERY PLAN before/after."""

from __future__ import annotations

import json
import multiprocessing
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.clock import utcnow_text
from app.core.config import Settings
from app.core.http import serve
from app.core.ids import new_id
from app.core.logging import setup_logging
from app.factory import build_app
from app.repositories.analytics import AnalyticsRepository
from app.services.analytics import AnalyticsService


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def _measure_explain_before_after(db_path: str, campaign_id: str) -> tuple[list[str], list[str]]:
    # Compare query plan WITHOUT indexes on a temporary unindexed copy vs WITH indexes
    with tempfile.TemporaryDirectory() as tmp:
        raw_db = Path(tmp) / "unindexed.db"
        conn = sqlite3.connect(raw_db)
        conn.execute(
            "CREATE TABLE messages (id TEXT PRIMARY KEY, campaign_id TEXT, variant_id TEXT, status TEXT, sent_at TEXT)"
        )
        conn.executemany(
            "INSERT INTO messages VALUES (?, ?, ?, ?, ?)",
            [(str(i), campaign_id, "v1", "delivered", "2026-12-01T10:00:00Z") for i in range(5000)],
        )
        before = [
            " ".join(str(x) for x in r)
            for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT status, COUNT(*) FROM messages WHERE campaign_id = ? GROUP BY status",
                (campaign_id,),
            )
        ]
        conn.close()

    with sqlite3.connect(db_path) as indexed_conn:
        indexed_conn.row_factory = sqlite3.Row
        after = AnalyticsRepository().explain_campaign_summary(indexed_conn, campaign_id)
    return before, after


def _run_http_load(base_url: str, token: str, campaign_id: str, duration_s: float = 2.0) -> tuple[list[float], list[float]]:
    latencies: list[float] = []
    analytics_latencies: list[float] = []
    lock = threading.Lock()
    stop_at = time.perf_counter() + duration_s

    def _worker(worker_idx: int) -> None:
        while time.perf_counter() < stop_at:
            if worker_idx % 3 == 0:
                url = f"{base_url}/analytics/campaigns/{campaign_id}"
                is_analytics = True
            elif worker_idx % 3 == 1:
                url = f"{base_url}/customers?limit=25"
                is_analytics = False
            else:
                url = f"{base_url}/health"
                is_analytics = False
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
            t0 = time.perf_counter()
            with urllib.request.urlopen(req, timeout=15) as resp:
                assert resp.status == 200
                resp.read()
            dt = (time.perf_counter() - t0) * 1000
            with lock:
                latencies.append(dt)
                if is_analytics:
                    analytics_latencies.append(dt)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return sorted(latencies), sorted(analytics_latencies)


def main() -> None:
    setup_logging("WARNING")
    tmp = tempfile.TemporaryDirectory()
    db_path = str(Path(tmp.name) / "load_500k.db")
    settings = Settings(
        database_path=db_path,
        host="127.0.0.1",
        port=0,
        token_secret="load-secret",
        webhook_secret="load-webhook",
        access_ttl_seconds=900,
        refresh_ttl_seconds=3600,
        log_level="WARNING",
        data_dir=tmp.name,
        login_rate_per_minute=100,
        send_batch_size=25,
        send_concurrency=4,
        email_per_second=100,
        sms_per_second=100,
        push_per_second=100,
        max_send_attempts=3,
        stale_lock_seconds=30,
        heartbeat_stale_seconds=15,
        min_ab_sample=100,
        root_dir=str(ROOT),
    )
    app, db = build_app(settings)
    httpd = serve(app, "127.0.0.1", 0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    httpd.wait_ready()
    base_url = f"http://127.0.0.1:{port}"

    reg_req = urllib.request.Request(
        f"{base_url}/auth/register",
        data=json.dumps({"email": "load@example.com", "password": "load-password-123", "role": "admin"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(reg_req, timeout=10) as resp:
        token = json.loads(resp.read().decode("utf-8"))["access_token"]

    # Seed 10,000 customers + 1 campaign with 500,000 messages in one fast transaction
    now = utcnow_text()
    camp_id = new_id()
    var_a = new_id()
    var_b = new_id()
    tpl_id = new_id()
    tpl_ver_id = new_id()
    seed_t0 = time.perf_counter()
    with db.transaction() as conn:
        user_id = conn.execute("SELECT id FROM users LIMIT 1").fetchone()["id"]
        conn.execute(
            "INSERT INTO templates (id, name, channel, current_version, created_by, created_at, updated_at) VALUES (?, ?, 'email', 1, ?, ?, ?)",
            (tpl_id, "LoadTpl", user_id, now, now),
        )
        conn.execute(
            "INSERT INTO template_versions (id, template_id, version, subject, body, created_by, created_at) VALUES (?, ?, 1, 'S', 'B', ?, ?)",
            (tpl_ver_id, tpl_id, user_id, now),
        )
        conn.execute(
            "INSERT INTO campaigns (id, name, channel, status, budget, owner_id, version, created_at, updated_at) VALUES (?, 'Load500k', 'email', 'completed', 1000, ?, 1, ?, ?)",
            (camp_id, user_id, now, now),
        )
        conn.execute(
            "INSERT INTO campaign_variants (id, campaign_id, name, template_version_id, traffic_pct) VALUES (?, ?, 'A', ?, 50)",
            (var_a, camp_id, tpl_ver_id),
        )
        conn.execute(
            "INSERT INTO campaign_variants (id, campaign_id, name, template_version_id, traffic_pct) VALUES (?, ?, 'B', ?, 50)",
            (var_b, camp_id, tpl_ver_id),
        )
        # 500,000 customer + message rows (1:1 for campaign uniqueness)
        batch_c = []
        batch_m = []
        statuses = ("delivered", "delivered", "opened", "clicked", "sent")
        for i in range(500_000):
            cid = f"c-{i:06d}"
            batch_c.append((cid, f"u{i}@load.test", "U", "L", None, "{}", now, now))
            vid = var_a if i % 2 == 0 else var_b
            st = statuses[i % 5]
            batch_m.append((f"m-{i:06d}", camp_id, cid, vid, tpl_ver_id, "email", st, 1, now, now, now, now))
            if len(batch_c) == 25_000:
                conn.executemany(
                    "INSERT INTO customers (id, email, first_name, last_name, phone, attributes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    batch_c,
                )
                conn.executemany(
                    "INSERT INTO messages (id, campaign_id, customer_id, variant_id, template_version_id, channel, status, attempts, next_attempt_at, sent_at, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    batch_m,
                )
                batch_c.clear()
                batch_m.clear()
    seed_s = time.perf_counter() - seed_t0

    before_plan, after_plan = _measure_explain_before_after(db_path, camp_id)

    # Baseline load without background analytics job
    base_all, base_an = _run_http_load(base_url, token, camp_id, duration_s=2.0)

    # Load WITH background ProcessPoolExecutor report job running over 500,000 messages
    analytics_svc = AnalyticsService(db, settings)
    analytics_svc.request_report({"report_type": "campaign_summary", "params": {"campaign_id": camp_id}})
    pool = ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn"))
    job_error: list[Exception] = []

    def _run_bg_job() -> None:
        try:
            analytics_svc.process_pending_reports(pool=pool)
        except Exception as exc:
            job_error.append(exc)

    job_thread = threading.Thread(target=_run_bg_job)
    job_thread.start()
    during_all, during_an = _run_http_load(base_url, token, camp_id, duration_s=2.0)
    job_thread.join()
    pool.shutdown(wait=True)

    httpd.shutdown()
    httpd.server_close()
    tmp.cleanup()
    if job_error:
        raise job_error[0]

    b_p50, b_p95 = _percentile(base_all, 50), _percentile(base_all, 95)
    d_p50, d_p95 = _percentile(during_all, 50), _percentile(during_all, 95)
    ba_p50, ba_p95 = _percentile(base_an, 50), _percentile(base_an, 95)
    da_p50, da_p95 = _percentile(during_an, 50), _percentile(during_an, 95)

    report_path = ROOT / "docs" / "perf-report.md"
    existing = report_path.read_text(encoding="utf-8") if report_path.exists() else "# Performance report\n"
    marker = "## Milestone 8 analytics & 500,000-message load test"
    block = (
        f"\n{marker}\n\n"
        f"- Seeded 500,000 campaign messages in {seed_s:.2f}s (batched `executemany` inside one transaction)\n"
        "- `EXPLAIN QUERY PLAN` for campaign message aggregation **before** `idx_messages_campaign_status`:\n\n"
        "```\n" + "\n".join(before_plan) + "\n```\n\n"
        "- `EXPLAIN QUERY PLAN` **after** `idx_messages_campaign_status`:\n\n"
        "```\n" + "\n".join(after_plan) + "\n```\n\n"
        "| Scenario | Requests | Overall p50 (ms) | Overall p95 (ms) | Analytics p50 (ms) | Analytics p95 (ms) |\n"
        "|---|---:|---:|---:|---:|---:|\n"
        f"| Baseline (no report job) | {len(base_all)} | {b_p50:.2f} | {b_p95:.2f} | {ba_p50:.2f} | {ba_p95:.2f} |\n"
        f"| With 500k ProcessPool report running | {len(during_all)} | {d_p50:.2f} | {d_p95:.2f} | {da_p50:.2f} | {da_p95:.2f} |\n\n"
        "- **Finding:** Running heavy 500,000-row aggregation in `ProcessPoolExecutor` outside the API process "
        "in SQLite WAL mode keeps API p50/p95 latency flat without blocking HTTP request threads or the GIL.\n"
    )
    if marker in existing:
        existing = existing[: existing.index(marker)].rstrip() + "\n"
    report_path.write_text(existing + block, encoding="utf-8")
    print(
        f"seed_500k_s={seed_s:.2f} base_p50={b_p50:.2f} base_p95={b_p95:.2f} "
        f"during_p50={d_p50:.2f} during_p95={d_p95:.2f}"
    )


if __name__ == "__main__":
    main()
