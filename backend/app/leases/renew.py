"""Renew: extend the current holder's lease. Requires the latest fencing token and an unexpired lease.

Renewal and expiry race on the task row lock. Whichever transaction commits first wins: a renew
that lands before the deadline extends the lease; one that lands after is rejected with
LEASE_EXPIRED and the holder must stop writing.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from .common import OpResult, audit, fetch_lease, lock_task, record_event, state_of
from .rules import decide_renew

EXTEND_TASK_SQL = text("""
UPDATE tasks
SET lease_expires_at = clock_timestamp() + make_interval(secs => :secs),
    lease_seconds = :secs_int,
    renew_count = renew_count + 1,
    updated_at = now()
WHERE id = CAST(:task_id AS uuid)
""")

EXTEND_LEASE_SQL = text("""
UPDATE leases
SET expires_at = clock_timestamp() + make_interval(secs => :secs),
    renewals = renewals + 1
WHERE id = CAST(:lease_id AS uuid)
""")


async def renew(
    engine: AsyncEngine,
    *,
    tenant: str,
    task_id: UUID,
    holder: str,
    fencing_token: int,
    lease_seconds: int | None,
    correlation_id: str,
    actor: str,
    request_id: str,
) -> OpResult:
    async with engine.begin() as conn:
        row = await lock_task(conn, tenant, task_id)
        if row is None:
            return OpResult.fail("TASK_NOT_FOUND")

        decision = decide_renew(state_of(row), row["db_now"], holder, fencing_token)
        if not decision.allowed:
            await record_event(
                conn,
                task_id=task_id,
                tenant=tenant,
                operation="renew",
                holder=holder,
                fencing_token=fencing_token,
                outcome="rejected",
                reason=decision.code or "",
                correlation_id=correlation_id,
            )
            await audit(
                conn,
                tenant=tenant,
                actor=actor,
                action="renew",
                resource=str(task_id),
                outcome=f"rejected:{decision.code}",
                request_id=request_id,
            )
            return OpResult.fail(decision.code or "NO_ACTIVE_LEASE")

        secs = lease_seconds if lease_seconds is not None else int(row["lease_seconds"])
        await conn.execute(
            EXTEND_TASK_SQL, {"task_id": str(task_id), "secs": float(secs), "secs_int": secs}
        )
        await conn.execute(
            EXTEND_LEASE_SQL, {"lease_id": str(row["current_lease_id"]), "secs": float(secs)}
        )
        await record_event(
            conn,
            task_id=task_id,
            tenant=tenant,
            operation="renew",
            holder=holder,
            fencing_token=fencing_token,
            outcome="renewed",
            reason="",
            correlation_id=correlation_id,
        )
        await audit(
            conn,
            tenant=tenant,
            actor=actor,
            action="renew",
            resource=str(task_id),
            outcome="renewed",
            request_id=request_id,
        )
        lease = await fetch_lease(conn, row["current_lease_id"])
        return OpResult.success(lease=lease)
