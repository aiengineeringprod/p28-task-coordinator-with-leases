"""FastAPI application: routes, authentication, error envelope and operations endpoints.

All routes live under /api/v1 except health, metrics and the OpenAPI pages. Every operation needs
X-API-Key except health and metrics. Mutations that can have side effects take Idempotency-Key.
"""

import logging
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest
from sqlalchemy.exc import SQLAlchemyError

from . import service
from .auth import Identity
from .config import Settings
from .contracts import (
    CONTRACT_VERSION,
    AuditView,
    ErrorResponse,
    LeaseAcquire,
    LeaseRelease,
    LeaseRenew,
    LeaseView,
    OperationMetrics,
    Principal,
    ScenarioRun,
    ScenarioSummary,
    SnapshotView,
    SourceView,
    SweepResult,
    TaskCreate,
    TaskView,
    TaxonomyEntry,
    TimelineView,
    WriteCreate,
    WriteView,
)
from .db import create_engine
from .errors import ERROR_TAXONOMY, DomainError
from .knowledge import read_source
from .policy import authorize
from .scenarios import load_scenarios, run_scenario
from .store import Store
from .telemetry import configure_tracing

logger = logging.getLogger("p28")
IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        pattern=r"^[\w.-]+$",
        description="Required for task submission and fenced writes. Replays with the same body return the original.",
    ),
]
ACTIVE_LEASES = Gauge(
    "p28_active_leases", "Tasks currently holding an unexpired lease (read from PostgreSQL)"
)
LEASED_TASKS = Gauge("p28_leased_tasks", "Tasks in the leased state across tenants")
PENDING_TASKS = Gauge("p28_pending_tasks", "Tasks waiting for a lease across tenants")


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configured = settings or Settings.from_env()
        app.state.settings = configured
        app.state.engine = create_engine(configured.database_url)
        app.state.store = Store(app.state.engine)
        tracing = configure_tracing()
        try:
            yield
        finally:
            await app.state.engine.dispose()
            if tracing:
                tracing.shutdown()

    app = FastAPI(
        title="P28 | Task Coordinator with Leases",
        version="1.0.0",
        description=(
            "Coordinate work with time-bound leases and fencing tokens. Each acquire issues a new "
            "token; only the latest token may renew, release or write. Expired leases are reclaimed "
            "with a bounded retry budget. Rejected stale writes are recorded and shown on the timeline. "
            "All operations except health and metrics require X-API-Key. Submission, fenced writes and "
            "the sweep endpoint take an Idempotency-Key or operate on the latest token."
        ),
        lifespan=lifespan,
        responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 500)},
        swagger_ui_parameters={"persistAuthorization": False},
        openapi_tags=[
            {"name": "Tasks", "description": "Submit, read, list and cancel tasks."},
            {
                "name": "Leases",
                "description": "Acquire, renew, release and reclaim time-bound leases.",
            },
            {
                "name": "Writes",
                "description": "Fenced writes: every write carries its fencing token.",
            },
            {"name": "Coordinator", "description": "Snapshot, timeline and operational metrics."},
            {"name": "Contracts", "description": "Error taxonomy and replayable scenarios."},
            {"name": "Governance", "description": "Audit trail for the caller's tenant."},
            {"name": "Knowledge", "description": "Allowlisted learning source."},
            {"name": "Session", "description": "Authenticated identity."},
            {"name": "Operations", "description": "Health, readiness and Prometheus metrics."},
        ],
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def error_response(request: Request, status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            content={
                "error": {"code": code, "message": message},
                "request_id": getattr(request.state, "request_id", str(uuid4())),
            },
        )

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        logger.warning("request_rejected code=%s request_id=%s", exc.code, request.state.request_id)
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Field names only: payload content is user data and is never echoed.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        return error_response(request, 422, "VALIDATION_FAILED", f"Invalid fields: {fields}")

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        logger.error(
            "database_error type=%s request_id=%s", type(exc).__name__, request.state.request_id
        )
        return error_response(request, 500, "INTERNAL_FAILURE", "See server logs using request_id")

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error(
            "request_failed type=%s request_id=%s", type(exc).__name__, request.state.request_id
        )
        return error_response(request, 500, "INTERNAL_FAILURE", "See server logs using request_id")

    @app.get("/health/live", tags=["Operations"], summary="Process liveness")
    async def live() -> dict[str, str]:
        return {"status": "alive", "contract": CONTRACT_VERSION}

    @app.get("/health/ready", tags=["Operations"], summary="Database readiness")
    async def ready(request: Request) -> dict[str, str]:
        try:
            await request.app.state.store.ping()
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.error("readiness_failed type=%s", type(exc).__name__)
            raise DomainError(503, "DATABASE_UNAVAILABLE", "Database is not ready") from exc
        return {"status": "ready"}

    @app.get(
        "/metrics",
        tags=["Operations"],
        summary="Prometheus metrics (gauges read from PostgreSQL)",
        description="Active leases and queue gauges are read from the database at scrape time.",
    )
    async def metrics(request: Request) -> Response:
        gauges = await request.app.state.store.gauges()
        LEASED_TASKS.set(gauges["leased"])
        PENDING_TASKS.set(gauges["pending"])
        ACTIVE_LEASES.set(gauges["leased"])
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get(
        "/api/v1/session",
        tags=["Session"],
        summary="Authenticated identity",
        response_model=Principal,
    )
    async def session(principal: Identity) -> Principal:
        return principal

    @app.get(
        "/api/v1/taxonomy",
        response_model=list[TaxonomyEntry],
        tags=["Contracts"],
        summary="Normalised error taxonomy",
    )
    async def taxonomy(principal: Identity) -> list[TaxonomyEntry]:
        return [
            TaxonomyEntry(category=c, retryable=r, http_status=s, meaning=m)
            for c, (r, s, m) in ERROR_TAXONOMY.items()
        ]

    @app.get(
        "/api/v1/scenarios",
        response_model=list[ScenarioSummary],
        tags=["Contracts"],
        summary="Replayable lease scenarios from the fixture set",
    )
    async def scenarios(principal: Identity) -> list[ScenarioSummary]:
        return [
            ScenarioSummary(
                name=s["name"],
                description=s["description"],
                steps=len(s["steps"]),
                expected_codes=s["expected_codes"],
            )
            for s in load_scenarios()["scenarios"]
        ]

    @app.post(
        "/api/v1/scenarios/{name}/run",
        response_model=ScenarioRun,
        tags=["Contracts"],
        summary="Run one scenario on a fresh task",
        description="Runs the fixture steps through the real lease operations and returns each step and the timeline.",
    )
    async def run_named_scenario(name: str, principal: Identity, request: Request) -> ScenarioRun:
        authorize(principal, "scenario")
        return await run_scenario(
            request.app.state.engine,
            request.app.state.store,
            request.app.state.settings,
            principal,
            name,
            request.state.request_id,
        )

    @app.post(
        "/api/v1/tasks",
        response_model=TaskView,
        status_code=201,
        tags=["Tasks"],
        summary="Submit a task for leasing",
        description=(
            "Creates a pending task for the caller's tenant. Tenant and caller come from the API key. "
            "Returns 201 for a new task and 200 with the original task on replay of the same Idempotency-Key "
            "and body. A different body under the same key returns 409."
        ),
        responses={200: {"model": TaskView}},
    )
    async def submit(
        body: TaskCreate,
        principal: Identity,
        idempotency_key: IdempotencyKey,
        request: Request,
        response: Response,
    ) -> TaskView:
        authorize(principal, "submit")
        row, created = await service.submit_task(
            request.app.state.engine,
            request.app.state.store,
            request.app.state.settings,
            principal,
            body,
            idempotency_key,
            request.state.request_id,
        )
        response.status_code = 201 if created else 200
        return TaskView.model_validate(row)

    @app.get(
        "/api/v1/tasks",
        response_model=list[TaskView],
        tags=["Tasks"],
        summary="List the tenant's tasks",
    )
    async def list_tasks(
        principal: Identity,
        request: Request,
        status: Annotated[
            str | None, Query(pattern="^(pending|leased|completed|failed|cancelled)$")
        ] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> list[TaskView]:
        authorize(principal, "read")
        rows = await request.app.state.store.list_tasks(principal.tenant_id, status, limit)
        return [TaskView.model_validate(r) for r in rows]

    @app.get(
        "/api/v1/tasks/{task_id}",
        response_model=TaskView,
        tags=["Tasks"],
        summary="Read one task",
        responses={404: {"model": ErrorResponse}},
    )
    async def get_task(task_id: UUID, principal: Identity, request: Request) -> TaskView:
        authorize(principal, "read")
        row = await request.app.state.store.get_task(principal.tenant_id, task_id)
        if row is None:
            raise DomainError(404, "TASK_NOT_FOUND", "The task does not exist for this tenant")
        return TaskView.model_validate(row)

    @app.post(
        "/api/v1/tasks/{task_id}/cancel",
        response_model=TaskView,
        tags=["Tasks"],
        summary="Cancel a pending or leased task",
        description="Cancels the task and ends its lease. Any later write from the old holder is rejected as TASK_FINISHED.",
    )
    async def cancel(task_id: UUID, principal: Identity, request: Request) -> TaskView:
        authorize(principal, "cancel")
        await service.cancel_task(
            request.app.state.engine, principal, task_id, request.state.request_id
        )
        row = await request.app.state.store.get_task(principal.tenant_id, task_id)
        return TaskView.model_validate(row)

    @app.post(
        "/api/v1/tasks/{task_id}/lease",
        response_model=LeaseView,
        status_code=201,
        tags=["Leases"],
        summary="Acquire a lease and receive a fencing token",
        description=(
            "Grants the lease if the task is pending, or if its previous lease has expired (that lease is "
            "reclaimed first). The response carries the fencing token. Use it on every renew, release and write. "
            "A live lease returns 409 LEASE_HELD."
        ),
        responses={409: {"model": ErrorResponse}},
    )
    async def acquire_lease(
        task_id: UUID, body: LeaseAcquire, principal: Identity, request: Request
    ) -> LeaseView:
        authorize(principal, "acquire")
        result = await service.run_acquire(
            request.app.state.engine,
            request.app.state.settings,
            principal,
            task_id,
            body.holder,
            body.lease_seconds,
            request.state.request_id,
        )
        service.raise_for(result)
        return LeaseView.model_validate(result.lease)

    @app.post(
        "/api/v1/tasks/{task_id}/lease/renew",
        response_model=LeaseView,
        tags=["Leases"],
        summary="Renew the current lease",
        description="Extends the lease when the token is the latest, the lease is unexpired and the holder matches.",
        responses={409: {"model": ErrorResponse}},
    )
    async def renew_lease(
        task_id: UUID, body: LeaseRenew, principal: Identity, request: Request
    ) -> LeaseView:
        authorize(principal, "renew")
        result = await service.run_renew(
            request.app.state.engine,
            principal,
            task_id,
            body.holder,
            body.fencing_token,
            body.lease_seconds,
            request.state.request_id,
        )
        service.raise_for(result)
        return LeaseView.model_validate(result.lease)

    @app.post(
        "/api/v1/tasks/{task_id}/lease/release",
        response_model=TaskView,
        tags=["Leases"],
        summary="Release the lease voluntarily",
        responses={409: {"model": ErrorResponse}},
    )
    async def release_lease(
        task_id: UUID, body: LeaseRelease, principal: Identity, request: Request
    ) -> TaskView:
        authorize(principal, "release")
        result = await service.run_release(
            request.app.state.engine,
            principal,
            task_id,
            body.holder,
            body.fencing_token,
            request.state.request_id,
        )
        service.raise_for(result)
        row = await request.app.state.store.get_task(principal.tenant_id, task_id)
        return TaskView.model_validate(row)

    @app.post(
        "/api/v1/tasks/{task_id}/lease/reclaim",
        response_model=TaskView,
        tags=["Leases"],
        summary="Reclaim an expired lease (operator)",
        description="Only an expired lease can be reclaimed. Each reclaim spends the task's reclaim budget.",
        responses={409: {"model": ErrorResponse}},
    )
    async def reclaim_lease(task_id: UUID, principal: Identity, request: Request) -> TaskView:
        authorize(principal, "reclaim")
        result = await service.run_reclaim(
            request.app.state.engine, principal, task_id, request.state.request_id
        )
        service.raise_for(result)
        row = await request.app.state.store.get_task(principal.tenant_id, task_id)
        return TaskView.model_validate(row)

    @app.post(
        "/api/v1/leases/sweep",
        response_model=SweepResult,
        tags=["Leases"],
        summary="Reclaim every expired lease in the tenant",
    )
    async def sweep(principal: Identity, request: Request) -> SweepResult:
        authorize(principal, "reclaim")
        reclaimed = await service.run_sweep(
            request.app.state.engine, principal, request.state.request_id
        )
        return SweepResult(reclaimed=len(reclaimed), task_ids=reclaimed)

    @app.post(
        "/api/v1/tasks/{task_id}/writes",
        response_model=WriteView,
        status_code=201,
        tags=["Writes"],
        summary="Fenced write: progress or complete",
        description=(
            "Accepted only with the latest fencing token, an unexpired lease and the matching holder. "
            "Rejected writes are recorded and return 409 with the reason (for example FENCING_TOKEN_STALE). "
            "Replaying the same Idempotency-Key and body returns the stored record with 200. "
            "drop_response simulates a lost response: the write is applied and the client gets 409 UNKNOWN_OUTCOME."
        ),
        responses={200: {"model": WriteView}, 409: {"model": ErrorResponse}},
    )
    async def write(
        task_id: UUID,
        body: WriteCreate,
        principal: Identity,
        idempotency_key: IdempotencyKey,
        request: Request,
        response: Response,
    ) -> WriteView:
        authorize(principal, "write")
        result = await service.run_write(
            request.app.state.engine,
            principal,
            task_id,
            body,
            idempotency_key,
            request.state.request_id,
        )
        service.raise_for(result)
        response.status_code = 200 if result.replayed else 201
        return WriteView.model_validate(result.write)

    @app.get(
        "/api/v1/tasks/{task_id}/timeline",
        response_model=TimelineView,
        tags=["Coordinator"],
        summary="Lease timeline for one task",
        description="Every acquire, renew, release, reclaim, write and rejection in order, plus the write records.",
    )
    async def timeline(task_id: UUID, principal: Identity, request: Request) -> TimelineView:
        authorize(principal, "read")
        data = await request.app.state.store.timeline(principal.tenant_id, task_id)
        if data is None:
            raise DomainError(404, "TASK_NOT_FOUND", "The task does not exist for this tenant")
        return TimelineView.model_validate(
            {
                **data,
                "task": TaskView.model_validate(data["task"]),
            }
        )

    @app.get(
        "/api/v1/coordinator/snapshot",
        response_model=SnapshotView,
        tags=["Coordinator"],
        summary="Tenant snapshot for the lease timeline view",
    )
    async def snapshot(principal: Identity, request: Request) -> SnapshotView:
        authorize(principal, "read")
        raw = await request.app.state.store.snapshot(principal.tenant_id)
        return SnapshotView.model_validate(
            {**raw, "tasks": [TaskView.model_validate(t) for t in raw["tasks"]]}
        )

    @app.get(
        "/api/v1/coordinator/metrics",
        response_model=OperationMetrics,
        tags=["Coordinator"],
        summary="Operation counts, rejected writes and lease handoffs (last hour)",
    )
    async def coordinator_metrics(principal: Identity, request: Request) -> OperationMetrics:
        authorize(principal, "read")
        return OperationMetrics.model_validate(
            await request.app.state.store.operation_metrics(principal.tenant_id)
        )

    @app.get(
        "/api/v1/audit",
        response_model=list[AuditView],
        tags=["Governance"],
        summary="Audit events for the caller's tenant",
    )
    async def audit(
        principal: Identity, request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 50
    ) -> list[AuditView]:
        authorize(principal, "read")
        rows = await request.app.state.store.list_audit(principal.tenant_id, limit)
        return [AuditView.model_validate(r) for r in rows]

    @app.get(
        "/api/v1/knowledge/source/{module}",
        response_model=SourceView,
        tags=["Knowledge"],
        summary="Read one allowlisted source module",
    )
    async def source(module: str, principal: Identity) -> SourceView:
        path, text = read_source(module)
        return SourceView(module=module, path=path, source=text)

    return app


app = create_app()
