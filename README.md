# P28: Task coordinator with leases

Coordinate work with time-bound leases and fencing tokens. Each grant issues a new token. Only the
latest token may renew, release or write. Expired leases are reclaimed under a bounded retry budget,
and every rejected stale write is recorded on a visible timeline.

## Run with Docker Compose (primary path)
```bash
cp .env.example .env            # then replace each value with: openssl rand -hex 32
docker compose up --build -d
open http://127.0.0.1:5228       # UI; sign in with P28_OPERATOR_KEY from .env
curl -s http://127.0.0.1:5228/health/ready   # via the UI proxy; expect {"status":"ready"}
```
Swagger UI is at `http://127.0.0.1:5228/docs` (proxied to the API). Tests run in containers with
`docker compose --profile test run --rm tests`.

> **Status of this checkout:** the Docker engine did not respond during the build session, so
> `docker compose config` and `docker compose up` were **not run** here. The stack was verified
> natively instead (see below and `docs/verification.md`).

## Screenshots
| | |
|---|---|
| [About this Project](docs/screenshots/about-project.png) | [Code Explained](docs/screenshots/code-explained.png) |
| [Tools & Frameworks](docs/screenshots/tools-frameworks.png) | [Term Glossary](docs/screenshots/term-glossary.png) |
| [API Explorer](docs/screenshots/api-explorer.png) | [Coordinator Board (rejected stale write)](docs/screenshots/coordinator-board.png) |
| [Task Console](docs/screenshots/task-console.png) | [Audit Trail](docs/screenshots/audit-trail.png) |
| [Check My Understanding](docs/screenshots/understanding.png) | [Phone width](docs/screenshots/mobile.png) |

## What the coordinator does
- **Acquire** a pending task, or an expired one (the expired lease is reclaimed first). The response carries the fencing token.
- **Renew** within a renewal budget. A renewal after the deadline is refused with `LEASE_EXPIRED`.
- **Write** progress or complete, with the token. A stale token is refused with `FENCING_TOKEN_STALE` and kept on the timeline.
- **Release**, **reclaim** (operator or sweep) and **cancel**. A reclaim that exceeds the task's budget fails the task.
- **Replay** safely: submissions and writes take an `Idempotency-Key`. A lost response returns `UNKNOWN_OUTCOME`; replaying the same key applies the write once.
- **Scenarios**: six replayable fixtures run through the real operations, for example `stale-holder-after-pause`.

Stable codes and their meaning are listed in `GET /api/v1/taxonomy` and in the Term Glossary.

## Architecture
```text
ui (nginx :8080 -> 127.0.0.1:5228) --/api--> api (FastAPI :8000) --> PostgreSQL 16
                                              one transaction per operation, SELECT ... FOR UPDATE on the task
```
Details: `docs/architecture.md`. Decisions: `docs/ADR/0001-fencing-at-the-storage-boundary.md` and
`docs/ADR/0002-database-clock-and-row-locks.md`. Threats: `security/threat-model.md`.

Lease operations live in one file each: `backend/app/leases/acquire.py`, `renew.py`, `release.py`,
`reclaim.py`, plus `fenced_write.py` for the write gate and `rules.py` for the pure decisions.

## Local run without Docker (what was verified)
```bash
# 1. PostgreSQL 16+ on localhost; create database p28 and apply the schema
psql "postgresql://USER@127.0.0.1:5432/p28" -f deploy/init.sql
# 2. API
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -e '.[test]'
set -a; . ../.env; set +a
export DATABASE_URL="postgresql+asyncpg://USER@127.0.0.1:5432/p28"
export AUTH_KEYS="$(python -c 'import json,os;print(json.dumps({os.environ["P28_OPERATOR_KEY"]:{"tenant_id":"learning-lab","caller_id":"local-engineer","role":"operator"},os.environ["P28_VIEWER_KEY"]:{"tenant_id":"learning-lab","caller_id":"local-auditor","role":"viewer"}}))')"
uvicorn app.main:app --host 127.0.0.1 --port 8228
# 3. UI (second terminal)
cd frontend && npm ci && P28_API_URL=http://127.0.0.1:8228 node node_modules/vite/bin/vite.js --host 127.0.0.1
```
Open `http://127.0.0.1:5228`. The dev server port is 5228 and proxies `/api` to 8228.

## Tests
```bash
# Backend (unit, API, lease, fencing, races, adversarial, scenarios)
cd backend && TEST_DATABASE_URL="postgresql+asyncpg://USER@127.0.0.1:5432/p28_test" pytest -q
# Frontend
cd frontend && npm run typecheck && npm test && npm run build
```
Database tests need `TEST_DATABASE_URL` naming a database that starts with `p28_test`; they
skip with a message otherwise. Last run: backend 132 passed; frontend 28 passed (see `docs/verification.md`).

Benchmark: `P28_OPERATOR_KEY=... python eval/lease_bench.py` writes `eval/results.json`.

## Security
- X-API-Key maps to tenant, caller and role. Tenant identity is never read from a body.
- Deny by default per action. Viewers can read only.
- Strict schemas reject unknown fields. Holder identifiers are constrained to a safe pattern.
- Errors name fields, never values. Other tenants' tasks return 404.
- Source reading is allowlisted; configuration and key modules are not served.
- No model is called, so there is no prompt-injection path. Titles and notes are stored as data.
- `.env` is gitignored. Only `.env.example` is committed. No secrets appear in files.

## Troubleshooting
| Symptom | Cause and fix |
|---|---|
| API fails at start with "Every API key must be random" | A key in `AUTH_KEYS` is shorter than 32 characters or starts with `replace-`. Regenerate with `openssl rand -hex 32`. |
| `psql` or startup error: `syntax error at or near "only"` | The schema file was edited with a semicolon inside a comment. The loader splits on semicolons. |
| Database tests are skipped | `TEST_DATABASE_URL` is not set, or the database name does not start with `p28_test`. |
| `409 LEASE_HELD` on acquire | Another holder's lease is live. Wait for its deadline, or release it. |
| `409 FENCING_TOKEN_STALE` on a write | Expected after a newer grant. The holder must re-acquire and use the new token. |
| `409 UNKNOWN_OUTCOME` on a write | The write may have been applied. Replay with the same `Idempotency-Key`; do not send a new key. |
| UI shows "Could not reach the API" | The API is not running, or the proxy target is wrong (`P28_API_URL` for dev, `BACKEND_UPSTREAM` in Compose). |
| Vitest jsdom errors in a folder whose path contains a colon | Run Vitest from a colon-free copy of the frontend folder. |

## Known limitations and deferred controls
- **Not verified in this checkout:** Docker Compose, the container builds, live Azure, and OpenTelemetry export to a collector.
- Single-region PostgreSQL. No cross-region coordination or consensus.
- Holders wait by retrying; there is no queue of waiting holders or fairness policy.
- Renewal and reclaim budgets are per task. No per-tenant rate limit.
- Idempotency rows are kept indefinitely; no retention or deletion job.
- The Azure Bicep file is a target shape only. Key Vault references and private networking are not wired.
- The lost-response fault is an explicit demo flag (`drop_response`). Production clients should not set it.
- Audit rows live in the same database as the state they describe. An append-only external sink is deferred.
- No model is used, so there is no model evaluation. The benchmark measures the coordinator only.

<!-- COMPOSE_CI:START -->
## Portable Compose CI

The [Compose CI workflow](.github/workflows/compose-ci.yml) runs on pull requests,
pushes to `main`/`master`, and manual dispatch. It builds images, executes backend
and frontend tests, starts a fresh fixture stack, and checks readiness, OpenAPI
and Swagger through the UI proxy.
Browser scenarios are not part of this project's baseline CI gate.

Run the same checks from this project directory:

```bash
python3 .github/scripts/compose_ci.py --project-id p28
```

CI generates temporary credentials from `.env.example`; it does not read or
overwrite your `.env`. It removes only its own temporary Compose stack and volumes.
Safe summaries, redacted logs and available browser screenshots are written to
`ci-artifacts/` (git-ignored). No Azure credentials or paid model calls are required.

Workflow presence/configuration validation is not a hosted CI success claim,
live Azure verification or production certification.
<!-- COMPOSE_CI:END -->
