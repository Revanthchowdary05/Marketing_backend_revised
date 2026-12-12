"""Streaming background CSV customer importer with chunked commits."""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any

from app.core.clock import utcnow_text
from app.core.ids import new_id
from app.core.logging import get_logger, request_id_var
from app.db.connection import Database
from app.repositories.customers import CustomerRepository
from app.repositories.jobs import JobRepository
from app.schemas.validators import optional_attributes, optional_str, optional_tags, require_email, require_str

logger = get_logger("worker.importer")
CHUNK_SIZE = 1000


def _parse_row(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    cleaned: dict[str, Any] = {
        "email": (raw.get("email") or "").strip(),
        "first_name": (raw.get("first_name") or "").strip(),
        "last_name": (raw.get("last_name") or "").strip(),
        "phone": (raw.get("phone") or "").strip() or None,
    }
    attrs_raw = (raw.get("attributes") or "").strip()
    if attrs_raw:
        try:
            parsed_attrs = json.loads(attrs_raw)
        except json.JSONDecodeError as exc:
            raise ValueError("attributes must be valid JSON") from exc
        cleaned["attributes"] = parsed_attrs
    tags_raw = (raw.get("tags") or "").strip()
    if tags_raw:
        sep = "|" if "|" in tags_raw else ","
        cleaned["tags"] = [item.strip() for item in tags_raw.split(sep) if item.strip()]

    email = require_email(cleaned)
    first_name = require_str(cleaned, "first_name", max_len=100)
    last_name = require_str(cleaned, "last_name", max_len=100)
    phone = optional_str(cleaned, "phone", max_len=32)
    attributes = optional_attributes(cleaned) or {}
    tags = optional_tags(cleaned) or []
    now = utcnow_text()
    row = {
        "id": new_id(),
        "email": email,
        "first_name": first_name,
        "last_name": last_name,
        "phone": phone,
        "attributes": attributes,
        "created_at": now,
        "updated_at": now,
    }
    return row, tags


def _commit_chunk(
    db: Database,
    job_id: str,
    job_repo: JobRepository,
    cust_repo: CustomerRepository,
    chunk: list[tuple[dict[str, Any], list[str], dict[str, Any]]],
    errors_writer: csv.DictWriter[str],
    total_rows: int,
    ok_rows: int,
    error_rows: int,
) -> tuple[int, int]:
    if not chunk:
        return ok_rows, error_rows
    emails = [item[0]["email"] for item in chunk]
    valid_batch: list[tuple[dict[str, Any], list[str], dict[str, Any]]] = []
    with db.transaction() as conn:
        existing = job_repo.existing_emails_in(conn, emails)
        for row, tags, raw_row in chunk:
            if row["email"] in existing:
                error_rows += 1
                bad = dict(raw_row)
                bad["error"] = "duplicate email already exists in database"
                errors_writer.writerow(bad)
            else:
                valid_batch.append((row, tags, raw_row))
        if valid_batch:
            try:
                cust_repo.bulk_insert(conn, [item[0] for item in valid_batch])
                tag_cache: dict[str, str] = {}
                links: list[tuple[str, str]] = []
                for row, tags, _raw in valid_batch:
                    for tag_name in tags:
                        tag_id = tag_cache.get(tag_name)
                        if tag_id is None:
                            tag_id = cust_repo.ensure_tag(conn, tag_name, new_id())
                            tag_cache[tag_name] = tag_id
                        links.append((row["id"], tag_id))
                if links:
                    conn.executemany(
                        "INSERT OR IGNORE INTO customer_tags (customer_id, tag_id) VALUES (?, ?)",
                        links,
                    )
                ok_rows += len(valid_batch)
            except sqlite3.IntegrityError:
                # Fallback row-by-row if a concurrent API write inserted one email mid-chunk.
                for row, tags, raw_row in valid_batch:
                    try:
                        conn.execute("SAVEPOINT imp_row")
                        cust_repo.insert(conn, row)
                        for tag_name in tags:
                            tag_id = cust_repo.ensure_tag(conn, tag_name, new_id())
                            cust_repo.add_tag(conn, row["id"], tag_id)
                        conn.execute("RELEASE SAVEPOINT imp_row")
                        ok_rows += 1
                    except sqlite3.IntegrityError:
                        conn.execute("ROLLBACK TO SAVEPOINT imp_row")
                        conn.execute("RELEASE SAVEPOINT imp_row")
                        error_rows += 1
                        bad = dict(raw_row)
                        bad["error"] = "duplicate email conflict"
                        errors_writer.writerow(bad)
        job_repo.update_import_progress(
            conn,
            job_id,
            status="running",
            total_rows=total_rows,
            ok_rows=ok_rows,
            error_rows=error_rows,
            updated_at=utcnow_text(),
        )
    return ok_rows, error_rows


def run_import_job(db: Database, job_id: str, source_path: Path, error_path: Path) -> None:
    token = request_id_var.set(f"import-{job_id[:8]}")
    job_repo = JobRepository()
    cust_repo = CustomerRepository()
    total_rows = 0
    ok_rows = 0
    error_rows = 0
    seen_emails: set[str] = set()
    logger.info("import started file=%s", source_path.name)
    try:
        with db.transaction() as conn:
            job_repo.update_import_progress(
                conn,
                job_id,
                status="running",
                total_rows=0,
                ok_rows=0,
                error_rows=0,
                error_file=str(error_path),
                updated_at=utcnow_text(),
            )
        error_path.parent.mkdir(parents=True, exist_ok=True)
        with source_path.open("r", encoding="utf-8-sig", newline="") as src, error_path.open(
            "w", encoding="utf-8", newline=""
        ) as err_fp:
            reader = csv.DictReader(src)
            fieldnames = list(reader.fieldnames or ["email", "first_name", "last_name", "phone", "attributes", "tags"])
            if "error" not in fieldnames:
                fieldnames.append("error")
            err_writer = csv.DictWriter(err_fp, fieldnames=fieldnames, extrasaction="ignore")
            err_writer.writeheader()
            chunk: list[tuple[dict[str, Any], list[str], dict[str, Any]]] = []
            for raw_row in reader:
                total_rows += 1
                try:
                    row, tags = _parse_row(raw_row)
                except Exception as exc:
                    error_rows += 1
                    bad = dict(raw_row)
                    bad["error"] = getattr(exc, "details", [{"message": str(exc)}])[0]["message"] if hasattr(exc, "details") else str(exc)
                    err_writer.writerow(bad)
                    continue
                if row["email"] in seen_emails:
                    error_rows += 1
                    bad = dict(raw_row)
                    bad["error"] = "duplicate email within CSV file"
                    err_writer.writerow(bad)
                    continue
                seen_emails.add(row["email"])
                chunk.append((row, tags, raw_row))
                if len(chunk) >= CHUNK_SIZE:
                    ok_rows, error_rows = _commit_chunk(
                        db, job_id, job_repo, cust_repo, chunk, err_writer, total_rows, ok_rows, error_rows
                    )
                    chunk.clear()
            if chunk:
                ok_rows, error_rows = _commit_chunk(
                    db, job_id, job_repo, cust_repo, chunk, err_writer, total_rows, ok_rows, error_rows
                )
        now = utcnow_text()
        with db.transaction() as conn:
            job_repo.update_import_progress(
                conn,
                job_id,
                status="completed",
                total_rows=total_rows,
                ok_rows=ok_rows,
                error_rows=error_rows,
                error_file=str(error_path),
                updated_at=now,
                completed_at=now,
            )
        logger.info("import completed total=%s ok=%s errors=%s", total_rows, ok_rows, error_rows)
    except Exception as exc:
        logger.exception("import failed")
        now = utcnow_text()
        with db.transaction() as conn:
            job_repo.update_import_progress(
                conn,
                job_id,
                status="failed",
                total_rows=total_rows,
                ok_rows=ok_rows,
                error_rows=error_rows,
                error_message=str(exc),
                updated_at=now,
                completed_at=now,
            )
    finally:
        request_id_var.reset(token)
