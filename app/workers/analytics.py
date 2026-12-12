"""Process-pool CPU-heavy analytics & report workers. Arguments are primitive IDs/paths only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.db.connection import Database
from app.repositories.analytics import AnalyticsRepository


def score_customer(counts: dict[str, int]) -> dict[str, Any]:
    raw = (
        counts["delivered"] * 1
        + counts["opened"] * 3
        + counts["clicked"] * 5
        - counts["bounced"] * 4
        - counts["unsubscribed"] * 10
    )
    score = max(0, min(100, raw))
    tier = "high" if score >= 30 else ("medium" if score >= 10 else "low")
    return {"score": score, "tier": tier, **counts}


def generate_report_worker(db_path: str, report_type: str, params_json: str, out_path: str) -> str:
    """Top-level picklable worker executed in ProcessPoolExecutor with its own SQLite connection."""
    db = Database(db_path)
    repo = AnalyticsRepository()
    params = json.loads(params_json or "{}")
    with db.connection() as conn:
        if report_type == "campaign_summary":
            campaign_id = str(params["campaign_id"])
            summary = repo.campaign_summary(conn, campaign_id)
            variants = repo.variant_breakdown(conn, campaign_id)
            payload: dict[str, Any] = {
                "report_type": report_type,
                "campaign_id": campaign_id,
                "summary": summary,
                "variants": variants,
            }
        else:
            rows = repo.all_customer_engagement_counts(conn)
            scored = [{"customer_id": r["customer_id"], "email": r["email"], **score_customer(r)} for r in rows]
            payload = {"report_type": report_type, "customers": scored}

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return str(target)
