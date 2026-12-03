"""Application service: idempotent submission, cancellation and the lease operation facade.

Operations return an OpResult. The facade converts a failed result into a DomainError only
after the transaction has committed, so rejected stale writes are recorded as evidence.
"""

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from .contracts import Principal, TaskCreate
from .errors import LEASE_ERROR_CODES, DomainError
from .leases.acquire import acquire
from .leases.common import OpResult, audit, lock_task, record_event, state_of
from .leases.fenced_write import fenced_write
from .leases.reclaim import reclaim, sweep_expired
from .leases.release import release
from .leases.renew import renew
from .leases.rules import decide_cancel
from .policy import check_submission, clamp_lease_seconds, request_fingerprint, write_fingerprint
from .store import TASK_COLUMNS, Store
from .telemetry import FENCED_WRITES, LEASE_OPERATIONS, tracer

MESSAGES: dict[str, str] = {
    "TASK_NOT_FOUND": "The task does not exist for this tenant",
    "LEASE_HELD": "Another holder holds an unexpired lease on this task",
    "LEASE_EXPIRED": "The lease has expired. Stop writing and acquire again",
    "LEASE_NOT_EXPIRED": "The lease is still live and cannot be reclaimed",
    "NO_ACTIVE_LEASE": "The task has no active lease",
    "HOLDER_MISMATCH": "The holder does not own the current lease",
    "FENCING_TOKEN_STALE": "The fencing token is stale: a newer lease was granted. Write rejected",
    "FENCING_TOKEN_UNKNOWN": "The fencing token was never issued for this task",
    "RENEW_BUDGET_EXHAUSTED": "The renewal budget for this lease is spent",
    "RECLAIM_LIMIT_REACHED": "The reclaim limit was reached and the task failed",
    "TASK_FINISHED": "The task is already finished",
    "IDEMPOTENCY_CONFLICT": "This Idempotency-Key was used with a different request body",
    "UNKNOWN_OUTCOME": "The write was applied but the response was lost. Replay with the same Idempotency-Key",
}


def raise_for(result: OpResult) -> None:
    if result.ok:
        return
    code = result.code or "NO_ACTIVE_LEASE"
    if code == "TASK_NOT_FOUND":
        raise DomainError(404, code, MESSAGES[code])
    if code in LEASE_ERROR_CODES:
        raise DomainError(
            409, code, MESSAGES.get(code, "The operation conflicts with current state")
        )
    raise DomainError(409, "CONFLICT", "The operation conflicts with current state")


def _observe(operation: str, result: OpResult) -> None:
    LEASE_OPERATIONS.labels(operation, "ok" if result.ok else (result.code or "fail")).inc()


async def submit_task(
    engine: AsyncEngine,
    store: Store,
    settings: Any,
    principal: Principal,
    body: TaskCreate,
    idempotency_key: str,
    request_id: str,
) -> tuple[dict[str, Any], bool]:
    check_submission(body)
    fingerprint = request_fingerprint(principal, body)
    task_id = uuid4()
    lease_seconds = clamp_lease_seconds(
        body.lease_seconds,
        settings.default_lease_seconds,
        settings.min_lease_seconds,
        settings.max_lease_seconds,
    )
    async with engine.begin() as conn:
        inserted = (
            await conn.execute(
                text("""
                INSERT INTO tasks (id, tenant_id, caller_id, title, purpose, status, lease_seconds, max_renewals,
                                   max_reclaims, idempotency_key, request_fingerprint, correlation_id)
                VALUES (CAST(:id AS uuid), :tenant, :caller, :title, :purpose, 'pending', :lease, :renewals,
                        :reclaims, :idem, :fingerprint, :correlation)
                ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
                RETURNING id"""),
                {
                    "id": str(task_id),
                    "tenant": principal.tenant_id,
                    "caller": principal.caller_id,
                    "title": body.title,
                    "purpose": body.purpose,
                    "lease": lease_seconds,
                    "renewals": body.max_renewals,
                    "reclaims": body.max_reclaims,
                    "idem": idempotency_key,
                    "fingerprint": fingerprint,
                    "correlation": request_id,
                },
            )
        ).first()
        if inserted is None:
            prior = (
                (
                    await conn.execute(
                        text(
                            f"SELECT {TASK_COLUMNS}, request_fingerprint FROM tasks WHERE tenant_id = :tenant AND idempotency_key = :idem"
                        ),
                        {"tenant": principal.tenant_id, "idem": idempotency_key},
                    )
                )
                .mappings()
                .one()
            )
            if prior["request_fingerprint"] != fingerprint:
                raise DomainError(409, "IDEMPOTENCY_CONFLICT", MESSAGES["IDEMPOTENCY_CONFLICT"])
            return {k: v for k, v in prior.items() if k != "request_fingerprint"}, False
        await audit(
            conn,
            tenant=principal.tenant_id,
            actor=principal.caller_id,
            action="submit",
            resource=str(task_id),
            outcome="created",
            request_id=request_id,
        )
    row = await store.get_task(principal.tenant_id, task_id)
    assert row is not None
    return row, True


async def cancel_task(
    engine: AsyncEngine, principal: Principal, task_id: UUID, request_id: str
) -> dict[str, Any] | None:
    with tracer.start_as_current_span("task.cancel") as span:
        span.set_attribute("task.id", str(task_id))
        async with engine.begin() as conn:
            row = await lock_task(conn, principal.tenant_id, task_id)
            if row is None:
                raise_for(OpResult.fail("TASK_NOT_FOUND"))
            decision = decide_cancel(state_of(row))
            if not decision.allowed:
                await audit(
                    conn,
                    tenant=principal.tenant_id,
                    actor=principal.caller_id,
                    action="cancel",
                    resource=str(task_id),
                    outcome=f"rejected:{decision.code}",
                    request_id=request_id,
                )
                result = OpResult.fail(decision.code or "TASK_FINISHED")
            else:
                await conn.execute(
                    text("""UPDATE tasks SET status = 'cancelled', current_holder = NULL, current_lease_id = NULL,
                            lease_expires_at = NULL, finished_at = clock_timestamp(), updated_at = now()
                            WHERE id = CAST(:id AS uuid)"""),
                    {"id": str(task_id)},
                )
                if row["current_lease_id"] is not None:
                    await conn.execute(
                        text("""UPDATE leases SET status = 'released', ended_at = clock_timestamp(),
                                end_reason = 'CANCELLED' WHERE id = CAST(:id AS uuid) AND status = 'active'"""),
                        {"id": str(row["current_lease_id"])},
                    )
                await record_event(
                    conn,
                    task_id=task_id,
                    tenant=principal.tenant_id,
                    operation="cancel",
                    holder=row["current_holder"],
                    fencing_token=int(row["fence_counter"]),
                    outcome="cancelled",
                    reason="",
                    correlation_id=request_id,
                )
                await audit(
                    conn,
                    tenant=principal.tenant_id,
                    actor=principal.caller_id,
                    action="cancel",
                    resource=str(task_id),
                    outcome="cancelled",
                    request_id=request_id,
                )
                result = OpResult.success()
    _observe("cancel", result)
    raise_for(result)
    return None


async def run_acquire(
    engine, settings, principal, task_id, holder, lease_seconds, request_id
) -> OpResult:
    secs = clamp_lease_seconds(
        lease_seconds,
        settings.default_lease_seconds,
        settings.min_lease_seconds,
        settings.max_lease_seconds,
    )
    with tracer.start_as_current_span("lease.acquire") as span:
        span.set_attribute("task.id", str(task_id))
        span.set_attribute("lease.holder", holder)
        result = await acquire(
            engine,
            tenant=principal.tenant_id,
            task_id=task_id,
            holder=holder,
            lease_seconds=secs,
            correlation_id=request_id,
            actor=principal.caller_id,
            request_id=request_id,
        )
        span.set_attribute("lease.outcome", "granted" if result.ok else (result.code or "fail"))
    _observe("acquire", result)
    return result


async def run_renew(
    engine, principal, task_id, holder, token, lease_seconds, request_id
) -> OpResult:
    with tracer.start_as_current_span("lease.renew") as span:
        span.set_attribute("task.id", str(task_id))
        span.set_attribute("lease.fencing_token", token)
        result = await renew(
            engine,
            tenant=principal.tenant_id,
            task_id=task_id,
            holder=holder,
            fencing_token=token,
            lease_seconds=lease_seconds,
            correlation_id=request_id,
            actor=principal.caller_id,
            request_id=request_id,
        )
        span.set_attribute("lease.outcome", "renewed" if result.ok else (result.code or "fail"))
    _observe("renew", result)
    return result


async def run_release(engine, principal, task_id, holder, token, request_id) -> OpResult:
    with tracer.start_as_current_span("lease.release") as span:
        span.set_attribute("task.id", str(task_id))
        result = await release(
            engine,
            tenant=principal.tenant_id,
            task_id=task_id,
            holder=holder,
            fencing_token=token,
            correlation_id=request_id,
            actor=principal.caller_id,
            request_id=request_id,
        )
        span.set_attribute("lease.outcome", "released" if result.ok else (result.code or "fail"))
    _observe("release", result)
    return result


async def run_reclaim(engine, principal, task_id, request_id) -> OpResult:
    with tracer.start_as_current_span("lease.reclaim") as span:
        span.set_attribute("task.id", str(task_id))
        result = await reclaim(
            engine,
            tenant=principal.tenant_id,
            task_id=task_id,
            correlation_id=request_id,
            actor=principal.caller_id,
            request_id=request_id,
        )
        span.set_attribute("lease.outcome", "reclaimed" if result.ok else (result.code or "fail"))
    _observe("reclaim", result)
    return result


async def run_sweep(engine, principal, request_id) -> list[UUID]:
    with tracer.start_as_current_span("lease.sweep"):
        reclaimed = await sweep_expired(
            engine,
            tenant=principal.tenant_id,
            correlation_id=request_id,
            actor=principal.caller_id,
            request_id=request_id,
        )
    LEASE_OPERATIONS.labels("sweep", "ok").inc(len(reclaimed))
    return reclaimed


async def run_write(
    engine,
    principal,
    task_id,
    body,
    idempotency_key,
    request_id,
) -> OpResult:
    fingerprint = write_fingerprint(
        str(task_id), body.holder, body.fencing_token, body.kind, body.note
    )
    with tracer.start_as_current_span("fenced.write") as span:
        span.set_attribute("task.id", str(task_id))
        span.set_attribute("lease.fencing_token", body.fencing_token)
        result = await fenced_write(
            engine,
            tenant=principal.tenant_id,
            task_id=task_id,
            holder=body.holder,
            fencing_token=body.fencing_token,
            kind=body.kind,
            note=body.note,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            drop_response=body.drop_response,
            correlation_id=request_id,
            actor=principal.caller_id,
            request_id=request_id,
        )
        outcome = "accepted" if result.ok else (result.code or "fail")
        span.set_attribute("write.outcome", outcome)
    if result.write is not None and not result.replayed:
        FENCED_WRITES.labels(result.write["outcome"]).inc()
    _observe("write", result)
    return result
