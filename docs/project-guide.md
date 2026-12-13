# Marketing Operations Backend — Simple Complete Guide

> **Who is this guide for?** Anyone — even if you have **never written software before**. Every concept starts with an everyday analogy, then explains **what tool we used**, **why we chose it**, and **how it works inside the code**.

---

## 1. What Problem Does This Project Solve?

Imagine a small bakery team that wants to send birthday coupons, new-cake announcements, and weekly newsletters to thousands of customers. They need a system that can:

1. **Keep a clean customer address book** (with tags like `vip` and permission flags like "yes, email me" or "stop texting me").
2. **Group customers automatically** ("everyone in London who likes chocolate") and store reusable message letters with saved versions.
3. **Import big spreadsheets (50,000+ rows)** without freezing the system.
4. **Plan and launch marketing campaigns** (Email, SMS, Push) and freeze the exact recipient list at launch time.
5. **Send messages safely in the background**, retrying if a network hiccup happens, without ever sending the same campaign message twice.
6. **Track the marketing team's to-do tasks**, checklists, and overdue reminders.
7. **React to real-world events** (like a new signup or a customer clicking a link) automatically.
8. **Measure results** (open rates, click rates, A/B test winners) even across 500,000 messages without slowing anything down.

There is **no website frontend** here — instead, it is an **API backend** (a waiter taking structured orders over HTTP) with an interactive test screen (**Swagger UI**) at `http://127.0.0.1:8000/docs`.

---

## 2. How the System Is Organized (Architecture)

Think of the whole system as a **busy restaurant** with a **front counter**, a **kitchen**, and **one shared notebook (database)**:

```mermaid
flowchart LR
    User["User / Swagger UI / Scripts"] -->|"HTTP Requests (JSON / CSV)"| API["API Process (app/server.py)"]
    API -->|"Read & Write"| DB[("SQLite Database (WAL mode)")]
    Worker["Worker Process (app/workers/run.py)"] -->|"Claim Jobs, Send, Compute"| DB
    Worker -->|"Send Messages"| Providers["Mock Email / SMS / Push Providers"]
    Providers -->|"Signed Events (HMAC)"| API
```

### Why Two Separate Processes (`API` + `Worker`)?
- **API Process ([app/server.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/server.py)):** Answers fast requests right away (like "show me customer #5" or "log me in"). It never waits around for slow jobs like sending 10,000 emails or crunching 500,000 analytics rows.
- **Worker Process ([app/workers/run.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/workers/run.py)):** Works quietly in the background doing the heavy, slow tasks (sending messages, checking overdue tasks, advancing multi-day drip sequences, generating reports).

### The 3-Layer Rule Inside the API
Inside the `app/` folder, code is strictly divided into three jobs so nothing turns into spaghetti:

| Layer | Folder | Restaurant Analogy | What It Does (and Never Does) |
|---|---|---|---|
| **Routes** | [app/api/](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/api) | **Waiter** | Reads the HTTP request, checks permissions, hands the order to a Service, formats JSON/CSV. **Never** contains business rules or SQL. |
| **Services** | [app/services/](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/services) | **Chef / Manager** | Checks business rules ("can this campaign launch?"), opens database transactions, writes audit logs. **Never** sees HTTP or raw SQL. |
| **Repositories** | [app/repositories/](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/repositories) | **Pantry Librarian** | Holds **every single SQL statement** using safe `?` placeholders. Nothing outside this folder touches SQLite directly. |

**Why this matters:** Because rules live in `services/` and SQL lives in `repositories/`, we could replace our built-in HTTP server with FastAPI or SQLite with PostgreSQL later **without rewriting a single business rule**.

---

## 3. Tools Used, What They Do & Why We Chose Them

The core engine runs on **Python 3.11.9** with **FastAPI**, **Pydantic v2**, **Uvicorn**, **SQLAlchemy 2.x**, **Alembic**, and **pytest** ([requirements.txt](file:///c:/Users/bhavi/revanth/Marketing_backend_api/requirements.txt)):

| Need | Tool Used | What It Does | Why We Chose It |
|---|---|---|---|
| **Web Server & Router** | `FastAPI` + `Uvicorn` ([app/factory.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/factory.py), [app/server.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/server.py)) | Handles routing, `Depends(require_role(...))` RBAC, automatic Swagger UI (`/docs`) & ReDoc (`/redoc`). | Industry-standard Python API framework; swapped in cleanly on top of our existing `services/` layer. |
| **Database & ORM** | `SQLAlchemy 2.x` + `sqlite3` in **WAL mode** ([app/db/connection.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/db/connection.py), [app/db/models.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/db/models.py)) | Defines all tables as Python ORM models, compiles segment expressions safely, and manages sessions/transactions. | Gives typed table definitions, injection-safe expression trees, and easy portability to PostgreSQL. |
| **Migrations** | `Alembic` ([alembic/](file:///c:/Users/bhavi/revanth/Marketing_backend_api/alembic), [app/db/migrate.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/db/migrate.py)) | Runs numbered migration revisions (`001` … `008`) once and records them in `alembic_version`. | Standard Python schema migration tool; guarantees every machine gets identical tables in order. |
| **Input Validation** | `Pydantic v2` + validators ([app/schemas/](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/schemas)) | Checks emails, numbers, and required fields before Services run. | Gives Swagger UI typed schemas/examples and stops bad data with uniform `422` errors. |
| **Passwords & Tokens** | `hashlib.scrypt`, `hmac`, `secrets` ([app/core/security.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/core/security.py)) | Scrambles passwords with random salts and signs login tokens / webhooks. | Industry-standard cryptography built right into Python; passwords are never stored in plain text. |
| **CSV Imports** | `threading.Thread` + `csv` ([app/workers/importer.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/workers/importer.py)) | Streams huge CSV files line-by-line in the background. | Prevents a 50,000-row upload from blocking the API or eating all RAM. |
| **Concurrent Sending** | `asyncio` + `Semaphore` + `AsyncTokenBucket` ([app/workers/sender.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/workers/sender.py)) | Sends batches of messages concurrently while respecting per-second speed limits. | Sending is waiting on networks (I/O-bound); `asyncio` handles many waits at once cheaply. |
| **Heavy Analytics** | `multiprocessing.ProcessPoolExecutor` ([app/workers/analytics.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/workers/analytics.py)) | Spawns separate Python OS processes for big calculations. | Python's **GIL** (a lock that lets only one thread run Python math at a time) slows threads on CPU work; processes bypass the GIL. |
| **A/B Statistics** | `math.sqrt` + `math.erfc` ([app/services/analytics.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/services/analytics.py)) | Runs a two-proportion z-test to check if an A/B winner is real or luck. | Built-in math avoids false winners on tiny sample sizes. |
| **Testing** | `pytest` + `unittest` + `urllib` ([tests/](file:///c:/Users/bhavi/revanth/Marketing_backend_api/tests)) | Spins up fresh temporary databases and live Uvicorn test servers. | Every test starts from an empty DB so tests never interfere with each other. |

---

## 4. How the Database Stays Safe (Internal Mechanics)

SQLite by default only lets one thing write at a time and turns off some safety checks. In [app/db/connection.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/db/connection.py), every fresh connection immediately runs:

1. `PRAGMA journal_mode = WAL` — Changes are written to a side log (`-wal`) first. **Result:** People reading the API never wait for a background worker writing to the database.
2. `PRAGMA busy_timeout = 5000` — If two writers collide for a split second, the second one politely waits up to 5 seconds instead of failing immediately.
3. `PRAGMA foreign_keys = ON` — Prevents orphan data (you cannot create a consent for a fake customer ID).
4. `BEGIN IMMEDIATE` — Used whenever code reads something and then updates it (like launching a campaign or claiming queued messages). It locks writing from the start so two workers cannot read the same row and both think "it's mine!".
5. **One connection per thread/operation** — Connections are never shared across threads.

---

## 5. Deep Dive Into Every Milestone (Approach & Internals)

### Milestone 0: The Foundation Plumbing
- **What we built:** Config loader ([app/core/config.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/core/config.py)), structured logging ([app/core/logging.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/core/logging.py)), router & JSON errors ([app/core/http.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/core/http.py)), migration runner, `/health`, and Swagger UI at `/docs`.
- **Why every error looks identical:** Whether a user sends broken JSON (`400`), forgets to log in (`401`), lacks permission (`403`), asks for a missing ID (`404`), causes a duplicate (`409`), fails validation (`422`), or clicks too fast (`429`), the server returns:
  ```json
  {"error": {"code": "...", "message": "...", "request_id": "..."}}
  ```
  That `request_id` is also printed on every server log line so you can trace any error in seconds.

### Milestone 1: Customer Address Book ([migrations/002_customers.sql](file:///c:/Users/bhavi/revanth/Marketing_backend_api/migrations/002_customers.sql))
- **Soft Delete + Partial Unique Index:**
  - *Problem:* If we permanently delete a customer row, past campaign statistics break. But if we keep the row with a `deleted_at` timestamp, a normal `UNIQUE(email)` rule would block that person from signing up again later!
  - *Solution:* `CREATE UNIQUE INDEX idx_customers_email_active ON customers(email) WHERE deleted_at IS NULL`. Only *active* customers must have unique emails.
- **Keyset (Cursor) Pagination vs Offset:**
  - *Problem:* Asking SQLite for `OFFSET 90000 LIMIT 50` forces it to read and throw away 90,000 rows first — getting slower on every page.
  - *Solution:* We encode the last seen row's `(created_at, id)` into a base64 `cursor` and jump straight there using an index (`WHERE created_at < ?`). Listing 100,000 seeded customers takes **~6–17 ms** (well under the 300 ms goal).

### Milestone 2: Security, Roles & Audit Trail ([migrations/003_auth.sql](file:///c:/Users/bhavi/revanth/Marketing_backend_api/migrations/003_auth.sql))
- **4 Roles (RBAC):**
  - `viewer`: Can read data (`GET`), **never** modify anything (every write returns `403 Forbidden`).
  - `marketer`: Can create/edit customers, segments, templates, campaigns, tasks, and API keys.
  - `manager`: Marketer powers + can view team user list and audit logs.
  - `admin`: Full access, including creating users and changing user roles.
- **Tokens & API Keys:**
  - **Access Token** lasts 15 minutes (signed with HMAC-SHA256).
  - **Refresh Token** lasts 7 days, is stored only as a SHA-256 hash, and **rotates on every use** (the old one is immediately revoked so stolen tokens cannot be replayed).
  - **API Keys** (`mk_...`) are shown **once** at creation and verified by hashing what the caller sends.
- **Rate Limiting:** A per-IP **Token Bucket** ([app/core/ratelimit.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/core/ratelimit.py)) stops brute-force password guessing with `429 Too Many Requests`.
- **Audit Logs:** Written in the **same database transaction** as customer creates/updates/deletes so an action and its audit trail succeed or fail together.

### Milestone 3: Segments, Templates & 50,000-Row CSV Imports ([migrations/004_segments_templates_imports.sql](file:///c:/Users/bhavi/revanth/Marketing_backend_api/migrations/004_segments_templates_imports.sql))
- **Safe Segment Compiler ([app/segments/compiler.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/segments/compiler.py)):**
  - Users send a JSON rule tree (`AND` / `OR` groups with leaf rules like `attr.plan eq "pro"`).
  - *Why never trust raw SQL:* A malicious user could send `"; DROP TABLE customers;--`. Our compiler checks every field and operator against a strict **whitelist** and binds every value (even JSON paths) as `?` SQL parameters.
- **Versioned Templates ([app/services/templates.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/services/templates.py)):**
  - Every `PATCH /templates/{id}` adds a new `template_versions` row (`v1`, `v2`, `v3`…). Rendering uses simple `{{variable}}` regex replacement — no code can ever execute inside a template.
- **50,000-Row Background CSV Import ([app/workers/importer.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/workers/importer.py)):**
  - `POST /customers/import` returns `202 Accepted` in **~35 ms** with a `job_id`.
  - A background thread reads row-by-row, catches bad emails and duplicate emails (both inside the CSV and already in SQLite), commits every **1,000 rows**, and saves an error CSV downloadable at `/jobs/imports/{job_id}/errors`.
  - Meanwhile, `/health` and `/customers` stayed responsive under **61 ms** during a 50,000-row import!

### Milestone 4: Campaigns & Frozen Snapshots ([migrations/005_campaigns.sql](file:///c:/Users/bhavi/revanth/Marketing_backend_api/migrations/005_campaigns.sql))
- **State Machine:** One lookup dictionary (`ALLOWED_TRANSITIONS`) enforces legal status moves (`draft -> running/scheduled/cancelled`, `running -> paused/completed/cancelled`, etc.) and rejects illegal moves with `409 Conflict`.
- **Why Snapshot at Launch?**
  - Suppose you launch a campaign to "VIP customers", and 10 minutes later a colleague edits the "VIP" segment rules. Without a snapshot, the recipients would change mid-campaign!
  - Instead, `POST /campaigns/{id}/launch` runs inside **one `BEGIN IMMEDIATE` transaction**, checks the `version` column (**optimistic locking** — if two people click Launch at once, one wins and the other gets `409`), computes `(included - excluded) ∩ opted-in`, freezes the exact list into `campaign_audience`, and queues `messages`.
- **Single Consent Rule ([app/services/consent.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/services/consent.py)):** Both launch snapshot and the send worker call the exact same consent check function.

### Milestone 5: Messaging Engine & Crash Recovery ([app/workers/sender.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/workers/sender.py))
- **How Workers Claim Messages Safely:**
  ```sql
  UPDATE messages
  SET status = 'sending', locked_at = ?, worker_id = ?
  WHERE id IN (
      SELECT id FROM messages WHERE status = 'queued' AND next_attempt_at <= ? LIMIT ?
  )
  RETURNING ...
  ```
  Running this inside `BEGIN IMMEDIATE` guarantees two workers never grab the same message.
- **Concurrency vs Rate Limit:**
  - `asyncio.Semaphore` = **max simultaneous calls in flight** (e.g., 8 at a time).
  - `AsyncTokenBucket` = **max calls started per second** per channel (e.g., 20 emails/sec).
- **At-Least-Once + Idempotency:** If a worker is killed mid-batch (`sending` row left behind with an old `locked_at`), the scheduler resets stale rows back to `queued`, and each message carries a unique `idempotency_key` (`msg:<id>`) plus DB `UNIQUE(campaign_id, customer_id)` so no duplicate delivery occurs.
- **Retries & Mid-Send Unsubscribe:** Transient timeouts retry with exponential backoff + jitter until `MAX_SEND_ATTEMPTS`, then move to `dead` (dead-letter). Permanent bounces fail immediately. If a customer opts out *after* launch and *before* send, the worker catches it right before calling the provider and marks the message `skipped`.

### Milestone 6: Marketing Task Tracking ([migrations/006_tasks.sql](file:///c:/Users/bhavi/revanth/Marketing_backend_api/migrations/006_tasks.sql))
- **Dependency Graph & Cycle Detection:** Tasks can depend on other tasks (`A` waits for `B`). Before adding a link, a **Depth-First Search (DFS)** walks the graph — if adding the link creates a loop (`A -> B -> A`), it is rejected with `409 Conflict`. A task with unfinished dependencies cannot be marked `done`.
- **Templates:** A blueprint (`task_templates`) stores relative offsets like "launch minus 3 days". Instantiating it resolves all dates against an `anchor_date` and creates all linked tasks and subtasks in **one transaction**.
- **Overdue Alerts:** The background scheduler checks for overdue tasks and inserts notifications using `INSERT OR IGNORE` on `UNIQUE(task_id, kind, ref)` so running the check repeatedly never creates duplicate alerts.

### Milestone 7: Automation Sequences & Signed Webhooks ([migrations/007_automation_webhooks.sql](file:///c:/Users/bhavi/revanth/Marketing_backend_api/migrations/007_automation_webhooks.sql))
- **Decoupled Domain Events:** Creating a customer writes a `customer.created` row to `domain_events` without `CustomerService` ever importing messaging code. The background worker reads events and enrolls customers into matching sequences.
- **Persisted Multi-Step Sequences:** Instead of keeping `asyncio.sleep(3 days)` in memory (which dies on restart!), progress is saved in `sequence_enrollments` (`current_step`, `next_run_at`). Restarting the worker picks up right where it left off.
- **Signed, Idempotent, Out-of-Order Webhooks ([app/services/webhooks.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/services/webhooks.py)):**
  1. **Signature check:** Verifies `X-Webhook-Signature` using `HMAC-SHA256` + `hmac.compare_digest` (`401` on tampering).
  2. **Idempotency:** `INSERT OR IGNORE` on `UNIQUE(event_id)` in `message_events`. Replaying the same webhook 10 times produces the exact same state as sending it once.
  3. **Ranked Status:** `queued (0) < sent (1) < delivered (2) < opened (3) < clicked (4)`. If `opened` arrives before `delivered`, status becomes `opened` and never moves backward when `delivered` arrives later.

### Milestone 8: Analytics, Reporting & 500k Hardening ([migrations/008_analytics_health.sql](file:///c:/Users/bhavi/revanth/Marketing_backend_api/migrations/008_analytics_health.sql))
- **A/B Winner Z-Test:** Requires at least `MIN_AB_SAMPLE` deliveries per variant and checks statistical significance (`p < 0.05` via two-proportion z-test) before naming a winner — otherwise returns `"inconclusive"`.
- **Time Series:** SQL `strftime` groups counts by hour or day, and Python fills any zero-activity hours/days so dashboard charts have no gaps.
- **`ProcessPoolExecutor` Reports:** Heavy aggregation over 500,000 messages runs in separate OS processes (`app/workers/analytics.py`), keeping API response `p50` at **5.74 ms** and `p95` at **30.66 ms** even while a 500k report job runs concurrently.
- **Readiness (`/ready`):** Reports `200 ready` only when both SQLite responds **and** the worker process has written a fresh heartbeat in `worker_heartbeats`.

---

## 6. Quick Reference: Key Files

- Entry points: [app/server.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/server.py) (API), [app/workers/run.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/workers/run.py) (Worker)
- Wiring & Swagger UI: [app/factory.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/app/factory.py)
- Design decisions & trade-offs: [docs/decisions.md](file:///c:/Users/bhavi/revanth/Marketing_backend_api/docs/decisions.md)
- Concurrency explanation: [docs/concurrency.md](file:///c:/Users/bhavi/revanth/Marketing_backend_api/docs/concurrency.md)
- Query plans & 500k benchmark numbers: [docs/perf-report.md](file:///c:/Users/bhavi/revanth/Marketing_backend_api/docs/perf-report.md)
- Automated verification: [tests/](file:///c:/Users/bhavi/revanth/Marketing_backend_api/tests) (34 tests), [scripts/demo.py](file:///c:/Users/bhavi/revanth/Marketing_backend_api/scripts/demo.py) (7-step live walkthrough)
