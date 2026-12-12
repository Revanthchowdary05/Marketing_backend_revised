# Marketing Operations Backend

API-only marketing operations backend built with Python 3.11 standard library and SQLite (WAL mode).

## Project Layout

- `app/` — HTTP server, router, schemas, services, repositories, providers, segment compiler, background workers
- `migrations/` — Numbered `.sql` schema migrations applied at startup and tracked in `schema_migrations`
- `scripts/` — Seed, acceptance gate, load test, and end-to-end demo scripts
- `tests/` — `unittest` suite using temporary isolated SQLite databases
- `docs/` — Design decisions (`decisions.md`), concurrency notes (`concurrency.md`), query plans & load benchmarks (`perf-report.md`), and `openapi.json`

## Quick Start

Copy `.env.example` to `.env` and adjust values as needed, then run:

```powershell
python -m app.server
```

Run tests:

```powershell
python -m unittest discover -s tests -v
```

Seed 100,000 customers and verify Milestone 1 latency gate:

```powershell
python scripts/gate_customers.py
```
