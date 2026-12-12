# Performance report

## Milestone 1 list query

- Seeded rows: 100000
- Seed time: 10.90s (one transaction, executemany)
- List samples ms: 13.08, 7.17, 6.08, 6.29, 6.10
- Best list latency: 6.08 ms (gate is under 300 ms)
- EXPLAIN QUERY PLAN for the default keyset list:

```
5 0 0 SCAN c USING INDEX idx_customers_created_id
```
- Index `idx_customers_created_id` is a partial index on `(created_at, id)` for live rows, matching the default sort so page cost stays flat.
- Index `idx_customers_email_active` is partial so a soft-deleted email can be reused.
- `idx_customers_email_sort` and `idx_customers_last_name_sort` match the other exposed sorts.

## Milestone 8 analytics & 500,000-message load test

- Seeded 500,000 campaign messages in 16.71s (batched `executemany` inside one transaction)
- `EXPLAIN QUERY PLAN` for campaign message aggregation **before** `idx_messages_campaign_status`:

```
6 0 0 SCAN messages
10 0 0 USE TEMP B-TREE FOR GROUP BY
```

- `EXPLAIN QUERY PLAN` **after** `idx_messages_campaign_status`:

```
6 0 0 SEARCH messages USING COVERING INDEX idx_messages_campaign_status (campaign_id=?)
```

| Scenario | Requests | Overall p50 (ms) | Overall p95 (ms) | Analytics p50 (ms) | Analytics p95 (ms) |
|---|---:|---:|---:|---:|---:|
| Baseline (no report job) | 937 | 5.37 | 28.51 | 1148.33 | 1151.94 |
| With 500k ProcessPool report running | 871 | 5.74 | 30.66 | 1217.92 | 1224.66 |

- **Finding:** Running heavy 500,000-row aggregation in `ProcessPoolExecutor` outside the API process in SQLite WAL mode keeps API p50/p95 latency flat without blocking HTTP request threads or the GIL.
