# Verification: P28 task coordinator with leases

## Current fixture container release (2026-12-06)

The isolated Compose runner passed configuration, image builds, service readiness,
HTTP/OpenAPI/Swagger smoke checks, **132 backend, 28 frontend and 2 browser tests**,
with no skipped tests and successful owned-stack cleanup. Ten working captures
are refreshed in `docs/screenshots/` and linked from the README. The browser suite
checks stale-holder fencing and rejected-write audit evidence, knowledge/API pages,
seven-question grading and phone-width overflow of at most one pixel.

Evidence: [`results.json`](../../../quality/ci-checks/p28-browser-release/results.json).
Repeat from the project root:

```bash
python3 .github/scripts/compose_ci.py --project-id p28 --browser
```

This is source-fingerprinted, fixture-only worktree evidence using temporary
credentials and databases. It does not establish clean-checkout reproduction,
hosted Actions, live Azure deployment, collector delivery, sustained capacity or
independent acceptance. Existing databases were preserved.

## Historical native verification

Every PRD acceptance criterion maps to at least one automated test, a measured run, or an
explicit "not verified" entry. Counts are from the final run in this checkout.

## Environment of the run
- Backend: Python 3.14 (venv), FastAPI, SQLAlchemy 2 + asyncpg, PostgreSQL 18 on a native cluster
  (TCP 127.0.0.1:55452, databases `p28` and `p28_test`). The Dockerfile targets Python 3.11; it was not built.
- Frontend: Node 26, Vite 7, Vitest 5, React 19. Vitest and the build ran from a colon-free mirror
  copy under the project's scratchpad folder, because the workspace path contains a colon, which breaks
  Vitest's jsdom suites and some Vite tooling. The mirror holds the same source files.
- Docker: `timeout 15 docker info` returned an error once. Docker was not restarted. **`docker compose config`
  and `docker compose up --build -d` were not run.** Compose was not validated.
- Live Azure: not reachable here. This project makes no model calls, so no Azure OpenAI path exists to verify.

## Results

| Check | Command (summary) | Result |
|---|---|---|
| Backend unit + API + DB suite | `pytest -q` with `TEST_DATABASE_URL` on `p28_test` | **132 passed, 0 failed, 0 skipped** |
| Backend unit (no database) | rules, contracts, policy, knowledge and scenario fixtures | 72 passed |
| Backend database-backed | API, lease operations, fencing, races, adversarial, scenarios | 60 passed |
| Backend lint | `ruff check app tests` | passed |
| Frontend typecheck | `tsc --noEmit` (mirror) | passed |
| Frontend unit | `vitest run` (mirror, jsdom) | **28 passed in 5 files, 0 failed** |
| Frontend build | `npm run build` (mirror) | passed (typecheck, then Vite build) |
| Live stack (native) | uvicorn 127.0.0.1:8228, `vite preview` 127.0.0.1:5228 | `/health/ready` ok; UI proxies `/api`; viewer key gets 403 on submit |
| Playwright smoke spec | `frontend/e2e/project.spec.ts` against the native stack | **2 passed** (connect, knowledge menu order, scenario run on the board, quiz page) |
| Race and fencing stability | `test_races.py` + `test_fencing.py`, run three times | 14 passed on each run |
| Screenshots | Playwright (Chromium) via `node`, against the live stack | 10 captured in `docs/screenshots/`; phone width has 0 px horizontal overflow |
| OpenAPI export | `GET /openapi.json` from the live API | `api/openapi.json`: 21 paths, 22 operations |
| Latency workload | `eval/lease_bench.py`, 20 tasks, 8 workers, 3 renewals each | 140 operations, see `eval/results.json` |

## Acceptance criteria to tests

| PRD criterion (section 12) | Evidence | Tests / artifacts |
|---|---|---|
| Setup and execution work from a clean checkout using documented commands | Native path verified (venv install, `deploy/init.sql`, uvicorn, vite preview). Compose path **not run** | README local steps. Compose: not verified |
| API contracts and configuration are versioned | `CONTRACT_VERSION = p28.v1`; `POLICY_VERSION` on every audit row; scenario fixture `version`; OpenAPI exported | `test_api.py::test_openapi_documents_every_operation_with_summaries_and_tags`; `test_policy.py` |
| At least 10 positive, negative and boundary cases | 132 automated tests, including boundary cases for lease bounds, reclaim limit, renewal budget, expiry instant and token boundaries | `test_rules.py` (expiry inclusive at the deadline, reclaim limit boundary), `test_contracts.py` (bounds, holder pattern, clamping), `test_lease_ops.py` |
| Authorization and tenant isolation tests pass | Viewer denied on every mutation; other tenant gets 404 on read, acquire, write, cancel; listings never leak; tenant from body refused | `test_adversarial.py` (12), `test_api.py::test_viewer_cannot_submit`, `test_policy.py` (21) |
| Timeout, retry and unknown-outcome behaviour is demonstrated | Expiry refuses renew and write (`LEASE_EXPIRED`); expired lease reclaimed on acquire (retry); reclaim limit fails the task; lost response returns `UNKNOWN_OUTCOME` and replay applies once | `test_lease_ops.py::test_renew_after_expiry_is_refused`, `test_expired_lease_is_reclaimed_automatically_on_acquire`, `test_reclaim_limit_fails_the_task_instead_of_looping`; `test_fencing.py::test_lost_response_is_unknown_outcome_and_replay_applies_once`; `test_scenarios.py` (lost-response-replayed) |
| Traces and operational metrics are queryable | Per-task timeline API; tenant operation metrics API; Prometheus counters and gauges; spans per operation (no-op without an OTLP endpoint) | `test_api.py::test_snapshot_and_metrics_have_declared_shape`, `test_health_ready_and_prometheus_metrics`, `test_lease_ops.py::test_timeline_records_each_operation_in_order`. **Span export to a collector was not verified** |
| README covers architecture, local run, tests, security, troubleshooting | `README.md`, `docs/architecture.md`, `security/threat-model.md` | Document review |
| Known limitations and deferred controls documented | README "Known limitations" and `security/threat-model.md` residual risks | Document review |

## Fencing, expiry and race requirements (from the brief)

| Requirement | Test(s) |
|---|---|
| A stale token is rejected | `test_fencing.py::test_stale_token_is_rejected_after_a_newer_grant`, `test_rejected_stale_write_is_recorded_on_the_timeline`; `test_scenarios.py` (stale-holder-after-pause) |
| Expired leases are reclaimed | `test_lease_ops.py::test_expired_lease_is_reclaimed_automatically_on_acquire`, `test_sweep_reclaims_only_expired_leases`, `test_operator_reclaim_refuses_a_live_lease` |
| Renewal races | `test_races.py::test_renewals_racing_expiry_keep_tokens_consistent` (timeline invariant: every renew carries the token current at that point), `test_reclaim_and_acquire_race_never_duplicates_a_token`, `test_concurrent_acquires_grant_exactly_one_lease`, `test_identical_concurrent_writes_are_applied_once` |
| Future or forged tokens | `test_fencing.py::test_token_never_issued_is_rejected_as_unknown`; `test_adversarial.py::test_zero_or_negative_fencing_tokens_are_refused_before_the_database` |

## Not verified (explicit)
1. **Docker Compose**: neither `docker compose config --quiet` nor `docker compose up --build -d` was run; the engine did not respond and was not restarted.
2. **Container images**: `backend/Dockerfile` and `frontend/Dockerfile` were not built, so the `test` targets inside them were not run.
3. **Live Azure**: not reachable. No Azure deployment, no Bicep build, no managed identity, no Key Vault.
4. **Telemetry export**: spans are created but no OTLP collector was attached, so trace export was not verified.
5. **Playwright end-to-end spec** (`frontend/e2e`): ran against the native stack only (2 passed). It was not run against the Compose-served UI.
6. **Python 3.11**: the local run used Python 3.14, not the 3.11 image.
7. **Benchmark**: a single local run on one machine, not a declared production benchmark. Treat the numbers as a sample.
8. **Race tests**: they assert invariants over real concurrent transactions. They pass deterministically on this run, but a timing-based race is not a proof of absence.
