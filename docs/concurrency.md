# Concurrency Model

| Workload | Concurrency Model | Why |
|---|---|---|
| HTTP API requests | Async ASGI (`FastAPI` + `Uvicorn`) with sync route handlers run in AnyIO worker threads | FastAPI runs synchronous route handlers (which call `sqlite3`) in its threadpool automatically, keeping the ASGI event loop non-blocking while opening one SQLite connection per operation. |
| Sending messages (M5) | `asyncio` + `asyncio.Semaphore` + per-channel `AsyncTokenBucket` | I/O-bound provider calls; **concurrency limit** (`asyncio.Semaphore`) caps how many requests are in flight simultaneously, while **rate limit** (`AsyncTokenBucket`) caps how many calls per second can start over time. |
| SQLite inside async worker (M5) | `loop.run_in_executor` | `sqlite3` is synchronous/blocking; running it directly inside `async def` stalls the entire event loop. |
| Bulk CSV import (M3) | Background `threading.Thread` streaming with `csv` + chunked commits (every 1,000 rows) | Prevents blocking HTTP request threads and keeps memory flat on 50,000+ row uploads. |
| Heavy analytics & scoring (M8) | `multiprocessing.ProcessPoolExecutor` | CPU-bound aggregations bypass the Python GIL; only IDs are pickled across processes, and each worker opens its own SQLite connection. |
| Scheduler (M5–M7) | Dedicated loop in worker process | Periodically promotes scheduled campaigns, resets stale `sending` locks, detects overdue tasks, and advances sequence enrollments. |

## SQLite Concurrency Rules

1. One connection per thread/operation; never share a `sqlite3.Connection` across threads.
2. `PRAGMA journal_mode = WAL` so readers do not block the writer and the writer does not block readers.
3. `PRAGMA busy_timeout = 5000` to tolerate brief write contention.
4. `PRAGMA foreign_keys = ON` on every connection.
5. `BEGIN IMMEDIATE` for all read-then-write sequences so two writers never interleave or upgrade locks mid-transaction.
