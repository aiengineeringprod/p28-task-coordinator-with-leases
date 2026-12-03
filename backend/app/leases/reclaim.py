"""Reclaim: take back a lease whose deadline has passed, so the task can be granted again.

Reclaim is a retry. Each reclaim increments reclaim_count; past max_reclaims the task fails with
RECLAIM_LIMIT_REACHED instead of cycling forever. A live lease is never reclaimed.

Reclaim runs three ways: explicitly by an operator (POST .../reclaim), in bulk for a tenant
(POST /api/v1/leases/sweep), and automatically inside acquire when the previous lease expired.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from .common import OpResult, audit, lock_task, record_event, state_of
from .rules import decide_reclaim, reclaim_exceeds_limit

END_LEASE_SQL = text("""
UPDATE leases
SET status = 'reclaimed', ended_at = clock_timestamp(), end_reason = :reason
WHERE id = CAST(:lease_id AS uuid) AND status = 'active'
""")

REQUEUE_TASK_SQL = text("""
UPDATE tasks
SET status = 'pending',
    reclaim_count = reclaim_count + 1,
    current_holder = NULL,
    current_lease_id = NULL,
    lease_expires_at = NULL,
    updated_at = now()
WHERE id = CAST(:task_id AS uuid)
""")

FAIL_TASK_SQL = text("""
UPDATE tasks
SET status = 'failed',
    reclaim_count = reclaim_count + 1,
    current_holder = NULL,
    current_lease_id = NULL,
    lease_expires_at = NULL,
    error_code = 'RECLAIM_LIMIT_REACHED',
    finished_at = clock_timestamp(),
    updated_at = now()
WHERE id = CAST(:task_id AS uuid)
""")


async def reclaim_locked(
    conn: AsyncConnection,
    row: dict[str, Any],
    *,
    tenant: str,
    reason: str,
    correlation_id: str,
    actor: str,
    request_id: str,
) -> str:
    """Apply a reclaim to a task row the caller has locked and found expired. Returns 'pending' or 'failed'."""
    state = state_of(row)
    task_id = row["id"]
    failed = reclaim_exceeds_limit(state)
    await conn.execute(END_LEASE_SQL, {"lease_id": str(row["current_lease_id"]), "reason": reason})
    await conn.execute(FAIL_TASK_SQL if failed else REQUEUE_TASK_SQL, {"task_id": str(task_id)})
    outcome = "failed" if failed else "reclaimed"
    await record_event(
        conn,
        task_id=task_id,
        tenant=tenant,
        operation="reclaim",
        holder=row["current_holder"],
        fencing_token=state.fence_counter,
        outcome=outcome,
        reason=reason if not failed else "RECLAIM_LIMIT_REACHED",
        correlation_id=correlation_id,
    )
    await audit(
        conn,
        tenant=tenant,
        actor=actor,
        action="reclaim",
        resource=str(task_id),
        outcome=outcome,
        request_id=request_id,
    )
    return outcome


async def reclaim(
    engine: AsyncEngine,
    *,
    tenant: str,
    task_id: UUID,
    correlation_id: str,
    actor: str,
    request_id: str,
) -> OpResult:
    async with engine.begin() as conn:
        row = await lock_task(conn, tenant, task_id)
        if row is None:
            return OpResult.fail("TASK_NOT_FOUND")
        decision = decide_reclaim(state_of(row), row["db_now"])
        if not decision.allowed:
            await record_event(
                conn,
                task_id=task_id,
                tenant=tenant,
                operation="reclaim",
                holder=row["current_holder"],
                fencing_token=int(row["fence_counter"]),
                outcome="rejected",
                reason=decision.code or "",
                correlation_id=correlation_id,
            )
            await audit(
                conn,
                tenant=tenant,
                actor=actor,
                action="reclaim",
                resource=str(task_id),
                outcome=f"rejected:{decision.code}",
                request_id=request_id,
            )
            return OpResult.fail(decision.code or "NO_ACTIVE_LEASE")
        await reclaim_locked(
            conn,
            row,
            tenant=tenant,
            reason="OPERATOR_RECLAIM",
            correlation_id=correlation_id,
            actor=actor,
            request_id=request_id,
        )
        return OpResult.success()


async def sweep_expired(
    engine: AsyncEngine, *, tenant: str, correlation_id: str, actor: str, request_id: str
) -> list[UUID]:
    """Reclaim every expired lease in the tenant. Each reclaim re-checks under its own lock."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text("""
            SELECT id FROM tasks
            WHERE tenant_id = :tenant AND status = 'leased' AND lease_expires_at <= clock_timestamp()
            ORDER BY lease_expires_at"""),
            {"tenant": tenant},
        )
        candidates = [row[0] for row in result.all()]
    reclaimed: list[UUID] = []
    for task_id in candidates:
        outcome = await reclaim(
            engine,
            tenant=tenant,
            task_id=task_id,
            correlation_id=correlation_id,
            actor=actor,
            request_id=request_id,
        )
        if outcome.ok:
            reclaimed.append(task_id)
    return reclaimed
