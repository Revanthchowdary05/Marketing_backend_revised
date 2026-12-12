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
