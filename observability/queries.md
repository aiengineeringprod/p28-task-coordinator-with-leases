# Observability queries

Metrics and spans are emitted by the API process. Every lease operation records a span
(`lease.acquire`, `lease.renew`, `lease.release`, `lease.reclaim`, `lease.sweep`, `fenced.write`,
`task.cancel`) with `task.id`, the fencing token and the outcome code. Span attributes never
include notes, payloads or keys.

## Prometheus (scrape `http://127.0.0.1:5228/metrics` through the UI proxy, or the API directly)
```bash
curl -s http://127.0.0.1:5228/metrics | grep '^p28_'
# p28_lease_operations_total{operation="acquire",outcome="ok"} ...
# p28_lease_operations_total{operation="write",outcome="FENCING_TOKEN_STALE"} ...
# p28_fenced_writes_total{outcome="rejected"} ...
# p28_active_leases, p28_leased_tasks, p28_pending_tasks (read from PostgreSQL at scrape time)
```

## Tenant metrics through the API
```bash
curl -s http://127.0.0.1:5228/api/v1/coordinator/metrics -H "X-API-Key: $P28_OPERATOR_KEY"
curl -s http://127.0.0.1:5228/api/v1/tasks/<task_id>/timeline -H "X-API-Key: $P28_OPERATOR_KEY"
```

## SQL against the tables (read-only, for an incident review)
```sql
-- Leases that will expire soon, with holders and tokens
SELECT id, tenant_id, current_holder, fence_counter, lease_expires_at
FROM tasks WHERE status = 'leased' ORDER BY lease_expires_at LIMIT 20;

-- Every rejected write in the last hour, by reason
SELECT reason, count(*) FROM fenced_writes
WHERE outcome = 'rejected' AND created_at > now() - interval '1 hour'
GROUP BY reason ORDER BY count(*) DESC;

-- Reclaims in the last hour
SELECT task_id, holder, fencing_token, reason, at FROM lease_events
WHERE operation = 'reclaim' AND at > now() - interval '1 hour' ORDER BY at DESC;
```
