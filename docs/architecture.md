# Architecture: P28 task coordinator with leases

## Components
```text
 browser ──► ui (nginx, 127.0.0.1:5228) ──► /api, /docs, /openapi.json ──► api (FastAPI, internal :8000)
                                                                              │
                                                       one transaction per operation, row lock on tasks
                                                                              ▼
                                                             PostgreSQL 16 (tasks, leases, lease_events,
                                                             fenced_writes, audit_events)
```
- **API** (`backend/app/main.py`): authentication from `X-API-Key`, role policy, error envelope, OpenAPI.
- **Service** (`service.py`): idempotent submission, cancellation and the facade that raises a 409 only
  after a rejection has been committed, so the rejection is kept as evidence.
- **Lease operations** (`backend/app/leases/`): one module per operation.
  - `acquire.py` grants a lease and issues the next token; reclaims an expired lease first.
  - `renew.py` extends the current holder's lease within the renewal budget.
  - `release.py` gives the task back voluntarily.
  - `reclaim.py` takes back an expired lease (operator, sweep, or inside acquire).
  - `fenced_write.py` is the only way a holder changes state: progress or complete, idempotent per key.
  - `rules.py` holds the pure decisions; `common.py` holds the row lock, the database clock and event/audit helpers.
- **Read models** (`store.py`): timeline, snapshot and operation metrics, all tenant-filtered.
- **Scenarios** (`scenarios.py` + `fixtures/scenarios.json`): replayable runs through the real operations.

## Task state machine
```text
            acquire                 renew (budgeted)
 pending ───────────► leased ◄──────────────────┘
    ▲                  │  │
    │   release        │  │ expiry + acquire/reclaim (spends reclaim budget)
    └──────────────────┘  │
                          ├── complete (fenced write) ──► completed
                          ├── cancel ───────────────────► cancelled
                          └── reclaim beyond limit ─────► failed (RECLAIM_LIMIT_REACHED)
```

## A fenced write, step by step
1. The request is authenticated and the role checked (deny by default).
2. The transaction locks the task row (`SELECT ... FOR UPDATE`) and reads the database clock.
3. An idempotency lookup for (tenant, task, key): a replay returns the stored record.
4. The gate, in order: finished task, token equals the latest issued token, lease active,
   lease unexpired, holder matches.
5. The write and its timeline event are recorded, accepted or rejected, and the audit row is added.
6. Commit. A rejection then returns 409 with a stable code. An accepted `complete` also ends the lease.

## Sequences the UI animates
- **Acquire, renew, write**: the lane shows one segment per grant, the live segment pulses, the countdown is corrected to server time.
- **Stale write**: the old token is rejected, the chip turns red, and the rejection is listed with its reason.
- **Lost response**: the client receives `UNKNOWN_OUTCOME`; a replay with the same key returns the original record.

## Design decisions
See `docs/ADR/`. Summary: fencing is enforced at the storage boundary under the row lock (ADR-0001),
and time comes from one database clock under the same lock (ADR-0002).

## Scale and deferred work
One API process is stateless and the database holds all state, so more API replicas can share a
database. Load on a single hot task is bounded by its row lock. Multi-region coordination, a
distributed consensus store, and a queue of waiting holders are out of scope for this slice.
