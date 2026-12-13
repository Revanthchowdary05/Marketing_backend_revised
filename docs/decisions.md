# Architecture & Design Decisions

## 1. Standard-Library + SQLite Build (Constraint & Substitutions)

- **Context:** The assignment brief mentions FastAPI, SQLAlchemy 2.x, Alembic, and pytest, while the project guide specifies a Python standard-library + SQLite build (`Python 3.11.9`, `sqlite3 3.45.1`). We verified `pip 26.0.1` is available on the host, so the layered design (`api` -> `services` -> `repositories`) intentionally isolates HTTP and SQLite adapters so FastAPI/SQLAlchemy can be swapped in without rewriting service business logic.
- **Choice:** Implement strictly using the Python 3.11 standard library and SQLite in WAL mode with `busy_timeout = 5000`, `PRAGMA foreign_keys = ON`, and `BEGIN IMMEDIATE` for write transactions.
- **Substitutions:**
  - FastAPI -> `http.server.ThreadingHTTPServer` + custom regex `Router`, JSON helpers, and uniform error handler (`app/core/http.py`).
  - Pydantic -> `dataclasses` + validator functions raising `ValidationError` -> HTTP 422 (`app/schemas/validators.py`).
  - SQLAlchemy 2.x -> `sqlite3` repository layer with parameterized queries only (`app/repositories/`).
  - Alembic -> Numbered `.sql` migration runner tracked in `schema_migrations` (`app/db/migrate.py`).
  - pytest -> `unittest` with a fresh temporary SQLite database per test class (`tests/support.py`).
  - OpenAPI -> Generated/synced `docs/openapi.json` served at `/openapi.json` plus HTML index at `/docs`.
  - JWT -> Base64url JSON payload signed with HMAC-SHA256 + expiry (`app/core/security.py`).
  - bcrypt/argon2 -> `hashlib.scrypt` with per-user 16-byte random salt and `hmac.compare_digest`.
  - Jinja sandbox -> Safe `{{variable}}` regex substitution with no code execution.
  - Redis rate limiter -> Process-local `TokenBucketLimiter`; multi-instance deployments would replace this with a shared counter table or Redis.
  - Postgres `SKIP LOCKED` -> Atomic `UPDATE ... WHERE id IN (SELECT ... LIMIT :batch) RETURNING ...` inside `BEGIN IMMEDIATE` (supported on SQLite 3.45.1 >= 3.35).
- **Trade-off:** Zero external dependencies and deterministic local execution, at the cost of single-node rate-limit state and single-writer SQLite serialization (mitigated via WAL + short transactions).

## 2. Keyset (Cursor) Pagination for Customer Lists

- **Context:** Offset pagination (`LIMIT/OFFSET`) forces SQLite to scan and discard leading rows, making deep pages (e.g., page 5,000) slow.
- **Choice:** Keyset pagination encoding `(sort_value, id)` in a base64url cursor (`app/core/ids.py`), paired with partial indexes on `(created_at, id)`, `(email, id)`, and `(last_name, id)` where `deleted_at IS NULL`.
- **Alternatives:** `LIMIT/OFFSET` or opaque server-side cursor state.
- **Trade-off:** Constant-time page queries regardless of depth, at the cost of not supporting arbitrary direct page-number jumps.

## 3. Soft Delete & Partial Unique Email Index

- **Context:** Soft-deleted customers must be hidden from normal queries and allow their email address to be re-registered later.
- **Choice:** `deleted_at` timestamp column with `CREATE UNIQUE INDEX idx_customers_email_active ON customers(email) WHERE deleted_at IS NULL`.
- **Alternatives:** Moving deleted rows to an archive table or suffixing emails on delete.
- **Trade-off:** Preserves referential integrity for historical campaigns/messages while freeing live email uniqueness cleanly.

## 4. Service-Layer Audit Logs & Process-Local Auth Rate Limiting

- **Context:** Customer mutations must be audited atomically, and `/auth/login` and `/auth/register` need rate limiting.
- **Choice:** Write `audit_logs` inside `CustomerService._after_write` within the same `BEGIN IMMEDIATE` transaction as the mutation. Enforce rate limits in `app/api/auth.py` using `TokenBucketLimiter` keyed by `client_ip`.
- **Alternatives:** SQLite triggers or HTTP middleware for audit logs; shared DB counter table for rate limiting.
- **Trade-off:** Service-layer audits are explicit, testable, and guaranteed atomic with the business change (though developers must remember to invoke `_after_write` — covered by tests). Process-local token buckets avoid extra DB writes on failed logins; scaling to multiple API processes would require a shared counter table or Redis.

## 5. Whitelisted Segment Rule Compiler & Safe Template Rendering

- **Context:** Segment filter rules must support nested `AND`/`OR` logic and custom JSON attributes without SQL injection, and templates must render customer variables without executing arbitrary code.
- **Choice:** Compile segment rule trees via strict field/operator whitelists and `?`-bound parameters (including JSON path `'$.<key>'`) in `app/segments/compiler.py`. Render `{{var}}` placeholders via regex substitution in `app/services/templates.py`; missing variables default to `""` (and are reported in `missing_variables`), while `strict=True` rejects missing variables with HTTP 422.
- **Alternatives:** String-interpolated SQL or Jinja2.
- **Trade-off:** Zero SQL injection or SSTI surface and no external dependencies, while limiting segment expressions to the whitelisted operators.

## 6. Campaign State Machine, Optimistic Launch Snapshot & Clone Semantics

- **Context:** Campaign launches must snapshot the exact opted-in audience, reject concurrent duplicate launches, and isolate active campaigns from subsequent segment edits.
- **Choice:** Define legal transitions in `ALLOWED_TRANSITIONS` (`app/services/campaigns.py`), perform launch inside a single `BEGIN IMMEDIATE` transaction with optimistic `version` checking, materialize `campaign_audience` and queued `messages`, and enforce consent via one shared helper (`app/services/consent.py`). `clone()` copies name (`" (copy)"`), channel, budget, variants, and segment links into a fresh `draft` (`version=1`, `parent_id` set) while resetting `scheduled_at`, `launched_at`, audience, and messages.
- **Alternatives:** Re-evaluating segment rules dynamically during delivery or pessimistic table-wide locks.
- **Trade-off:** Snapshot materialization adds upfront rows at launch time, in exchange for immutable audience semantics and crash-safe queuing.

## 7. Table-Backed Queue, At-Least-Once Delivery & Crash Recovery

- **Context:** Multiple workers must claim messages without duplicates and survive mid-batch crashes.
- **Choice:** Use `messages` as a table-backed queue claimed atomically inside `BEGIN IMMEDIATE` via `UPDATE ... WHERE id IN (SELECT ... LIMIT :batch) RETURNING ...`. Deliver with **at-least-once** semantics paired with `UNIQUE(campaign_id, customer_id)` and deterministic provider `idempotency_key` (`msg:<id>`). The scheduler resets stale `sending` rows whose `locked_at` exceeds `STALE_LOCK_SECONDS`.
- **Alternatives:** External broker (RabbitMQ/Redis) or claiming exactly-once delivery.
- **Trade-off:** True exactly-once across an external provider boundary is impossible if a worker crashes after the provider accepts a call but before SQLite commits `sent`. At-least-once + provider idempotency keys yields effectively-once behavior with zero extra infrastructure.

## 8. Task Dependency DAG, Append-Only Activity & Idempotent Overdue Alerts

- **Context:** Marketing tasks can depend on other tasks, require an audit trail, and trigger overdue notifications from periodic scheduler runs.
- **Choice:** Detect cycles via DFS before inserting edges (`409 Conflict`) and block transitioning to `done` while dependencies remain incomplete. Record changes in append-only `task_activity`. Enforce idempotent overdue alerts via `UNIQUE(task_id, kind, ref)` with `INSERT OR IGNORE` in `notifications`.
- **Alternatives:** Relying on application-level checks before inserting notifications.
- **Trade-off:** DB-level uniqueness guarantees zero duplicate alerts even if two scheduler ticks overlap.

## 9. Ranked Webhook State Progression & Persisted Sequences

- **Context:** Provider webhooks can arrive out of order or be retried multiple times, and multi-step sequences must survive worker restarts.
- **Choice:** Enforce `UNIQUE(event_id)` via `INSERT OR IGNORE` in `message_events`, verify raw bodies with `hmac.compare_digest` (`401` on mismatch), and advance `messages.status` monotonically according to `STATUS_RANK` (`queued < sent < delivered < opened < clicked`), handling `bounced` and `unsubscribed` as terminal flags. Persist sequence state in `sequence_enrollments` (`current_step`, `next_run_at`) rather than long-lived `asyncio` sleeps.
- **Alternatives:** Last-write-wins webhook updates or in-memory `asyncio.sleep` tasks.
- **Trade-off:** Out-of-order events never corrupt state and sequences survive crashes/restarts cleanly.

## 10. ProcessPoolExecutor Analytics, Two-Proportion Z-Test & Readiness Heartbeat

- **Context:** Generating reports over 500,000 messages must not degrade API latency, A/B testing must avoid false winners on tiny samples, and `/ready` must detect dead workers.
- **Choice:** Offload heavy report generation to `ProcessPoolExecutor` (`app/workers/analytics.py`), passing only primitive DB path/IDs so each child opens its own SQLite connection in WAL mode. Require `MIN_AB_SAMPLE` per variant and `p < 0.05` on a two-proportion z-test before declaring a winner. Record periodic `worker_heartbeats` in the worker scheduler and check freshness in `GET /ready`.
- **Alternatives:** Computing heavy aggregations inline on API threads or returning raw A/B rate comparisons without statistical testing.
- **Trade-off:** Child process spawn/connection setup adds fixed overhead per report job, in exchange for isolated GIL-free execution and steady API tail latency.

## 11. Upgrading to Full Stack (FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, pytest)

- **Context:** After verifying `pip` works in the environment, the user confirmed third-party `pip` packages are allowed and requested FastAPI, SQLAlchemy 2.x, Alembic, and `asyncio` — aligning completely with the original brief's required stack.
- **Choice:**
  - HTTP & Validation: **FastAPI** + **Pydantic v2** (`app/schemas/api_models.py`) + **Uvicorn** (`app/server.py`, `app/core/http.py`) with `Depends(require_role(...))` (`app/api/deps.py`) and built-in Swagger UI (`/docs`) + ReDoc (`/redoc`).
  - Database & Migrations: **SQLAlchemy 2.x** (`app/db/connection.py` Engine + `SessionLocal` + `NullPool` + WAL/`BEGIN IMMEDIATE` listener, `app/db/models.py` ORM models, `app/segments/compiler.py` SQLAlchemy Core expressions) and **Alembic** (`alembic.ini`, `alembic/env.py`, `alembic/versions/001..008`, `app/db/migrate.py`).
  - Async & Testing: **`asyncio`** (`app/workers/sender.py`, `app/workers/run.py`, `app/providers/*`) and **`pytest`** (`requirements.txt`).
- **Alternatives:** Keeping custom `ThreadingHTTPServer` and raw `sqlite3` SQL runner.
- **Trade-off:** Adds external dependencies in `requirements.txt` (`fastapi`, `uvicorn`, `pydantic`, `sqlalchemy`, `alembic`, `httpx`, `pytest`), while proving our 3-layer architecture allowed upgrading both HTTP and DB/migration layers without rewriting `app/services/`.









