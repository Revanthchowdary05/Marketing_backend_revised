"""Campaign analytics, A/B z-test, engagement scores, time series, readiness, and ProcessPool reports."""

from __future__ import annotations

import json
import math
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.core.clock import parse_utc, utcnow, utcnow_text
from app.core.config import Settings
from app.core.errors import APIError, ValidationError
from app.core.ids import new_id
from app.db.connection import Database
from app.repositories.analytics import AnalyticsRepository
from app.repositories.campaigns import CampaignRepository
from app.repositories.customers import CustomerRepository
from app.schemas.validators import require_choice
from app.workers.analytics import generate_report_worker, score_customer

REPORT_TYPES = {"campaign_summary", "engagement_scores"}
repo = AnalyticsRepository()
camp_repo = CampaignRepository()
cust_repo = CustomerRepository()


def _rate(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator, 4)


def _report_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "report_type": row["report_type"],
        "status": row["status"],
        "params": json.loads(row["params"] or "{}"),
        "has_file": bool(row["file_path"]) and row["status"] == "completed",
        "error_message": row["error_message"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "completed_at": row["completed_at"],
    }


class AnalyticsService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def campaign_metrics(self, campaign_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            camp = camp_repo.get(conn, campaign_id)
            if camp is None:
                raise APIError(404, "not_found", "Campaign not found")
            summary = repo.campaign_summary(conn, campaign_id)
        sent_base = summary["sent_count"] or summary["total_messages"]
        delivered_base = summary["delivered_count"]
        return {
            "campaign_id": campaign_id,
            "campaign_name": camp["name"],
            "status": camp["status"],
            "channel": camp["channel"],
            "counts": summary,
            "rates": {
                "delivery_rate": _rate(summary["delivered_count"], sent_base),
                "open_rate": _rate(summary["opened_count"], delivered_base),
                "click_rate": _rate(summary["clicked_count"], delivered_base),
                "bounce_rate": _rate(summary["bounced_count"], sent_base),
                "unsubscribe_rate": _rate(summary["unsubscribed_count"], delivered_base or sent_base),
            },
        }

    def compare_campaigns(self, campaign_ids: list[str]) -> list[dict[str, Any]]:
        if not campaign_ids:
            raise ValidationError("Provide at least one campaign id", "ids")
        return [self.campaign_metrics(cid) for cid in campaign_ids]

    def ab_winner(self, campaign_id: str, metric: str = "click") -> dict[str, Any]:
        if metric not in ("click", "open"):
            raise APIError(400, "bad_request", "metric must be 'click' or 'open'")
        with self.db.connection() as conn:
            if camp_repo.get(conn, campaign_id) is None:
                raise APIError(404, "not_found", "Campaign not found")
            variants = repo.variant_breakdown(conn, campaign_id)

        metric_col = "clicked_count" if metric == "click" else "opened_count"
        enriched: list[dict[str, Any]] = []
        for v in variants:
            n = v["delivered_count"]
            x = v[metric_col]
            enriched.append(
                {
                    **v,
                    "sample_size": n,
                    "conversions": x,
                    "rate": _rate(x, n),
                }
            )

        if len(enriched) < 2:
            return {
                "campaign_id": campaign_id,
                "metric": metric,
                "min_sample": self.settings.min_ab_sample,
                "winner": "inconclusive",
                "reason": "need_at_least_two_variants",
                "variants": enriched,
            }

        ranked = sorted(enriched, key=lambda item: item["rate"], reverse=True)
        v1, v2 = ranked[0], ranked[1]
        n1, n2 = v1["sample_size"], v2["sample_size"]
        if n1 < self.settings.min_ab_sample or n2 < self.settings.min_ab_sample:
            return {
                "campaign_id": campaign_id,
                "metric": metric,
                "min_sample": self.settings.min_ab_sample,
                "winner": "inconclusive",
                "reason": "insufficient_sample",
                "variants": ranked,
            }

        x1, x2 = v1["conversions"], v2["conversions"]
        p1 = x1 / n1
        p2 = x2 / n2
        pooled = (x1 + x2) / (n1 + n2)
        if pooled <= 0.0 or pooled >= 1.0:
            z_score = 0.0
            p_value = 1.0
        else:
            se = math.sqrt(pooled * (1.0 - pooled) * ((1.0 / n1) + (1.0 / n2)))
            z_score = (p1 - p2) / se if se > 0 else 0.0
            p_value = math.erfc(abs(z_score) / math.sqrt(2.0))

        is_sig = p_value < 0.05
        return {
            "campaign_id": campaign_id,
            "metric": metric,
            "min_sample": self.settings.min_ab_sample,
            "winner": v1["variant_name"] if is_sig else "inconclusive",
            "winner_variant_id": v1["variant_id"] if is_sig else None,
            "reason": "statistically_significant" if is_sig else "not_statistically_significant",
            "z_score": round(z_score, 4),
            "p_value": round(p_value, 6),
            "variants": ranked,
        }

    def customer_engagement(self, customer_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            if cust_repo.get(conn, customer_id) is None:
                raise APIError(404, "not_found", "Customer not found")
            counts = repo.customer_engagement_counts(conn, customer_id)
        return {"customer_id": customer_id, **score_customer(counts)}

    def timeseries(self, campaign_id: str, interval: str = "hour") -> dict[str, Any]:
        if interval not in ("hour", "day"):
            raise APIError(400, "bad_request", "interval must be 'hour' or 'day'")
        with self.db.connection() as conn:
            if camp_repo.get(conn, campaign_id) is None:
                raise APIError(404, "not_found", "Campaign not found")
            raw_buckets = repo.timeseries_buckets(conn, campaign_id, interval)

        by_key = {b["bucket"]: b for b in raw_buckets if b["bucket"]}
        if not by_key:
            return {"campaign_id": campaign_id, "interval": interval, "series": []}

        fmt = "%Y-%m-%dT%H:00:00Z" if interval == "hour" else "%Y-%m-%d"
        step = timedelta(hours=1) if interval == "hour" else timedelta(days=1)
        keys = sorted(by_key.keys())
        cur = datetime.strptime(keys[0], fmt).replace(tzinfo=timezone.utc)
        end = datetime.strptime(keys[-1], fmt).replace(tzinfo=timezone.utc)

        series: list[dict[str, Any]] = []
        guard = 0
        while cur <= end and guard < 1000:
            key = cur.strftime(fmt)
            series.append(
                by_key.get(
                    key,
                    {"bucket": key, "total": 0, "delivered": 0, "opened": 0, "clicked": 0},
                )
            )
            cur += step
            guard += 1
        return {"campaign_id": campaign_id, "interval": interval, "series": series}

    def request_report(self, data: dict[str, Any], actor_id: str | None = None) -> dict[str, Any]:
        report_type = require_choice(data, "report_type", REPORT_TYPES)
        params = data.get("params") or {}
        if not isinstance(params, dict):
            raise ValidationError("params must be an object", "params")
        if report_type == "campaign_summary":
            cid = params.get("campaign_id")
            if not isinstance(cid, str) or not cid:
                raise ValidationError("params.campaign_id is required for campaign_summary", "params")
            with self.db.connection() as conn:
                if camp_repo.get(conn, cid) is None:
                    raise APIError(404, "not_found", "Campaign not found")

        report_id = new_id()
        now = utcnow_text()
        out_path = str(Path(self.settings.data_dir) / "reports" / f"{report_id}.json")
        with self.db.transaction() as conn:
            repo.insert_report(
                conn,
                {
                    "id": report_id,
                    "report_type": report_type,
                    "params": params,
                    "file_path": out_path,
                    "created_by": actor_id,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            row = repo.get_report(conn, report_id)
        assert row is not None
        return _report_dict(row)

    def get_report(self, report_id: str) -> dict[str, Any]:
        with self.db.connection() as conn:
            row = repo.get_report(conn, report_id)
            if row is None:
                raise APIError(404, "not_found", "Report not found")
            return _report_dict(row)

    def list_reports(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            return [_report_dict(r) for r in repo.list_reports(conn)]

    def download_report(self, report_id: str) -> bytes:
        with self.db.connection() as conn:
            row = repo.get_report(conn, report_id)
            if row is None:
                raise APIError(404, "not_found", "Report not found")
            if row["status"] != "completed" or not row["file_path"] or not Path(row["file_path"]).exists():
                raise APIError(409, "conflict", "Report is not ready for download")
            return Path(row["file_path"]).read_bytes()

    def process_pending_reports(self, pool: ProcessPoolExecutor | None = None) -> int:
        now = utcnow_text()
        with self.db.transaction() as conn:
            claimed = repo.claim_pending_reports(conn, now, limit=4)
        if not claimed:
            return 0

        own_pool = pool is None
        active_pool = pool or ProcessPoolExecutor(
            max_workers=2, mp_context=multiprocessing.get_context("spawn")
        )
        completed_count = 0
        try:
            futures = [
                (
                    item,
                    active_pool.submit(
                        generate_report_worker,
                        self.db.path,
                        str(item["report_type"]),
                        str(item["params"]),
                        str(item["file_path"]),
                    ),
                )
                for item in claimed
            ]
            for item, fut in futures:
                try:
                    out = fut.result(timeout=60)
                    with self.db.transaction() as conn:
                        repo.complete_report(conn, str(item["id"]), out, utcnow_text())
                    completed_count += 1
                except Exception as exc:
                    with self.db.transaction() as conn:
                        repo.fail_report(conn, str(item["id"]), str(exc), utcnow_text())
        finally:
            if own_pool:
                active_pool.shutdown(wait=True)
        return completed_count

    def record_heartbeat(self, worker_id: str) -> None:
        now = utcnow_text()
        with self.db.transaction() as conn:
            repo.upsert_heartbeat(conn, worker_id, now, os.getpid(), {})

    def readiness(self) -> tuple[int, dict[str, Any]]:
        try:
            with self.db.connection() as conn:
                conn.execute("SELECT 1").fetchone()
                hb = repo.latest_heartbeat(conn)
        except Exception:
            return 503, {"status": "down", "database": "error", "worker": "unknown"}

        if hb is None:
            return 503, {"status": "degraded", "database": "ok", "worker": "missing"}
        age = (utcnow() - parse_utc(str(hb["last_seen_at"]))).total_seconds()
        if age > self.settings.heartbeat_stale_seconds:
            return 503, {
                "status": "degraded",
                "database": "ok",
                "worker": "stale",
                "last_seen_at": hb["last_seen_at"],
                "age_seconds": round(age, 2),
            }
        return 200, {
            "status": "ready",
            "database": "ok",
            "worker": "ok",
            "worker_id": hb["worker_id"],
            "last_seen_at": hb["last_seen_at"],
        }
