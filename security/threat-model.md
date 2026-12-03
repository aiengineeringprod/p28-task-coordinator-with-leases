# Threat model (STRIDE) for the task coordinator with leases

Scope: the API, the PostgreSQL tables (tasks, leases, lease_events, fenced_writes, audit_events),
and the UI. There is no model call and no tool execution in this project, so prompt injection
is not a path here. Untrusted input is limited to request bodies, holder identifiers and titles.

| STRIDE | Threat | Control in this project | Residual risk / note |
|---|---|---|---|
| Spoofing | A caller presents a worker name it does not own | Holder must match the current lease **and** the latest fencing token (`HOLDER_MISMATCH`, `FENCING_TOKEN_STALE`) | Two processes sharing one holder name are distinguished only by token; holders should use unique names per process |
| Spoofing | A caller uses a valid key from another tenant | Tenant comes only from the API key; cross-tenant ids return 404 | Key distribution is out of scope; rotate keys via `.env` |
| Tampering | A paused holder writes after losing its lease | Fence gate under the task row lock; stale token rejected and recorded | The gate protects the coordinator's storage only, not downstream systems that the holder calls |
| Tampering | A client forges a future token to jump the queue | `FENCING_TOKEN_UNKNOWN` when the token exceeds the issued counter | None known |
| Tampering | Body injects `tenant_id` or extra fields | Strict Pydantic models (`extra="forbid"`) return 422 | None known |
| Repudiation | An operator denies reclaiming or cancelling a task | Audit rows with actor, action, resource, policy version, request id and outcome; lease_events timeline | Audit rows are in the same database; a separate append-only sink is a deferred control |
| Information disclosure | Error or log text leaks payload or other tenants' ids | Fixed messages; validation errors name fields, never values; 404 for foreign tasks | Telemetry carries task ids and tokens only; treat them as operational data |
| Information disclosure | Source endpoint reads secrets | Allowlisted modules only; `config.py` and `auth.py` are not listed | None known |
| Denial of service | A holder renews forever and starves the task | Renewal budget (`RENEW_BUDGET_EXHAUSTED`) | Per-tenant rate limits are deferred |
| Denial of service | A task reclaims endlessly | Reclaim budget per task; `RECLAIM_LIMIT_REACHED` fails the task | Global queue fairness is not modelled |
| Denial of service | Idempotency keys grow without bound | Key length capped at 128 characters; unique index per tenant and task | Retention for old idempotency rows is deferred |
| Elevation of privilege | A viewer key acquires, writes or reclaims | Deny-by-default role table checked before any lock (`FORBIDDEN_ROLE`) | None known |
| Elevation of privilege | A holder widens its own lease with a huge `lease_seconds` | Bounded to 1 to 120 seconds by schema and settings | Operators choose the ceiling with `MAX_LEASE_SECONDS` |

## Human intervention paths
- Operators reclaim a stuck task with `POST /api/v1/tasks/{id}/lease/reclaim`, or sweep the tenant with `POST /api/v1/leases/sweep`. Both write audit and timeline rows.
- Operators cancel with `POST /api/v1/tasks/{id}/cancel`. Any later write from the old holder is refused as `TASK_FINISHED`.
- Never edit lease rows by hand: that bypasses the fence and erases the evidence.

## Verified by tests
See `docs/verification.md` (tests named `test_fencing.py`, `test_adversarial.py`, `test_races.py`).
