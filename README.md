# Marketing Operations Backend

API-only marketing operations backend built with **FastAPI**, **Pydantic v2**, **SQLAlchemy 2.x**, **Alembic**, **Uvicorn**, **`asyncio`**, and **SQLite (WAL mode)**.

## Architecture Overview

- **API process (`app/server.py`)**: **FastAPI** + **Uvicorn** (`uvicorn app.server:app`), Pydantic v2 request schemas (`app/schemas/api_models.py`), built-in Swagger UI (`/docs`) & ReDoc (`/redoc`), `Depends(require_role(...))` RBAC, HMAC-signed access tokens, scrypt password hashing, SHA-256 API keys, per-IP token-bucket auth rate limiting, **SQLAlchemy 2.x** ORM models/sessions (`app/db/`), **Alembic** migrations (`alembic/`), and layered `api -> services -> repositories` separation.
- **Worker process (`app/workers/run.py`)**: Dedicated background process running:
  - Periodic **Scheduler** (due campaign promotion, stale-lock crash recovery, campaign completion, idempotent overdue task alerts, domain event dispatch, resumable sequence advancement, worker heartbeat).
  - Async **SendEngine** (`asyncio` + `asyncio.Semaphore` concurrency limit + per-channel `AsyncTokenBucket` rate limit + `loop.run_in_executor` for blocking SQLite calls).
  - **ProcessPoolExecutor** for CPU-heavy analytics reports (`app/workers/analytics.py`).
- **CSV Import (`app/workers/importer.py`)**: Background `threading.Thread` streaming uploads with `csv.DictReader` and committing every 1,000 rows so the API stays responsive.

## Documentation

- [Beginner-Friendly Complete Project Guide](docs/project-guide.md)
- [Design Decisions](docs/decisions.md)
- [Concurrency Model](docs/concurrency.md)
- [Performance & EXPLAIN Report](docs/perf-report.md)
- [OpenAPI Spec](docs/openapi.json)
- [Milestone Progress](PROGRESS.md)

## Setup & Running

Install dependencies and copy `.env.example` to `.env`:

```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
```

Start the API server (migrations in `migrations/` apply automatically on startup):

```powershell
python -m app.server
# or: python -m uvicorn app.server:app --host 127.0.0.1 --port 8000
```

Open interactive **Swagger UI** at `http://127.0.0.1:8000/docs` (or ReDoc at `http://127.0.0.1:8000/redoc`).

Start the background worker process in a second terminal:

```powershell
python -m app.workers.run
```

## Seeding, Tests, Gates & Demo

Seed sample customers:

```powershell
python scripts/seed.py --customers 1000
```

Run the full test suite (`pytest` or `unittest`):

```powershell
python -m pytest -v
```

Run acceptance gates and benchmarks:

```powershell
python scripts/gate_customers.py      # M1: 100k customer list latency < 300ms
python scripts/gate_m3_import.py      # M3: 50k CSV import while API stays responsive
python scripts/load_test.py           # M8: 500k messages analytics load test + EXPLAIN QUERY PLAN
python scripts/demo.py                # End-to-end 7-step demonstration
```

## Main API Flows (`curl` examples)

```bash
# 1. Health & Readiness
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/ready

# 2. Register first admin user & capture access token
curl -X POST http://127.0.0.1:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@example.com","password":"StrongPassword123!","role":"admin"}'

# 3. Create customer and opt in to email
curl -X POST http://127.0.0.1:8000/customers \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"email":"ada@example.com","first_name":"Ada","last_name":"Lovelace","tags":["vip"],"attributes":{"plan":"pro"}}'

curl -X PUT http://127.0.0.1:8000/customers/$CUSTOMER_ID/consents/email \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status":"opted_in"}'

# 4. Create segment & versioned template
curl -X POST http://127.0.0.1:8000/segments \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"VIP Pro","rules":{"op":"AND","conditions":[{"field":"tag","operator":"eq","value":"vip"},{"field":"attr.plan","operator":"eq","value":"pro"}]}}'

curl -X POST http://127.0.0.1:8000/templates \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Welcome","channel":"email","subject":"Hi {{first_name}}","body":"Welcome {{first_name}} ({{attr.plan}})!"}'

# 5. Create & launch campaign with frozen snapshot
curl -X POST http://127.0.0.1:8000/campaigns \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Spring Launch","channel":"email","include_segment_ids":["'$SEG_ID'"],"variants":[{"name":"A","template_id":"'$TPL_ID'","traffic_pct":100}]}'

curl -X POST http://127.0.0.1:8000/campaigns/$CAMP_ID/launch \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"version":1}'

# 6. Bulk CSV import & error report
curl -X POST http://127.0.0.1:8000/customers/import \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: text/csv" --data-binary @customers.csv
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/jobs/imports/$JOB_ID/errors

# 7. Analytics & async report
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/analytics/campaigns/$CAMP_ID
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/analytics/campaigns/$CAMP_ID/ab
```
