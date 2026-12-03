"""Acquire: grant a time-bound lease and issue a new fencing token.

An expired lease on the task is reclaimed inside the same transaction before the grant, so a
crashed holder never blocks the task. The grant increments the task's fence counter; the new
value is the holder's token. Any earlier token is stale from this moment on.
"""

from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from .common import OpResult, audit, fetch_lease, lock_task, record_event, state_of
from .reclaim import reclaim_locked
from .rules import decide_acquire, is_expired

GRANT_SQL = text("""
UPDATE tasks
SET status = 'leased',
    fence_counter = fence_counter + 1,
    current_lease_id = CAST(:lease_id AS uuid),
    current_holder = :holder,
    lease_expires_at = clock_timestamp() + make_interval(secs => :secs),
    lease_seconds = :secs_int,
    renew_count = 0,
    updated_at = now()
WHERE id = CAST(:task_id AS uuid)
RETURNING fence_counter
""")

INSERT_LEASE_SQL = text("""
INSERT INTO leases (id, task_id, tenant_id, holder, fencing_token, status, acquired_at, expires_at, renewals)
VALUES (CAST(:lease_id AS uuid), CAST(:task_id AS uuid), :tenant, :holder, :token, 'active',
        clock_timestamp(), clock_timestamp() + make_interval(secs => :secs), 0)
""")


async def acquire(
    engine: AsyncEngine,
    *,
    tenant: str,
    task_id: UUID,
    holder: str,
    lease_seconds: int,
    correlation_id: str,
    actor: str,
    request_id: str,
) -> OpResult:
    async with engine.begin() as conn:
        row = await lock_task(conn, tenant, task_id)
        if row is None:
            return OpResult.fail("TASK_NOT_FOUND")

        if row["status"] == "leased" and is_expired(row["lease_expires_at"], row["db_now"]):
            outcome = await reclaim_locked(
                conn,
                row,
                tenant=tenant,
                reason="LEASE_EXPIRED",
                correlation_id=correlation_id,
                actor=actor,
                request_id=request_id,
            )
            if outcome == "failed":
                return OpResult.fail("RECLAIM_LIMIT_REACHED")
            row = await lock_task(conn, tenant, task_id)
            assert row is not None

        decision = decide_acquire(state_of(row), row["db_now"])
        if not decision.allowed:
            await record_event(
                conn,
                task_id=task_id,
                tenant=tenant,
                operation="acquire",
                holder=holder,
                fencing_token=None,
                outcome="rejected",
                reason=decision.code or "",
                correlation_id=correlation_id,
            )
            await audit(
                conn,
                tenant=tenant,
                actor=actor,
                action="acquire",
                resource=str(task_id),
                outcome=f"rejected:{decision.code}",
                request_id=request_id,
            )
            return OpResult.fail(decision.code or "LEASE_HELD")

        lease_id = uuid4()
        token = (
            await conn.execute(
                GRANT_SQL,
                {
                    "lease_id": str(lease_id),
                    "holder": holder,
                    "secs": float(lease_seconds),
                    "secs_int": lease_seconds,
                    "task_id": str(task_id),
                },
            )
        ).scalar_one()
        await conn.execute(
            INSERT_LEASE_SQL,
            {
                "lease_id": str(lease_id),
                "task_id": str(task_id),
                "tenant": tenant,
                "holder": holder,
                "token": token,
                "secs": float(lease_seconds),
            },
        )
        await record_event(
            conn,
            task_id=task_id,
            tenant=tenant,
            operation="acquire",
            holder=holder,
            fencing_token=token,
            outcome="granted",
            reason="",
            correlation_id=correlation_id,
        )
        await audit(
            conn,
            tenant=tenant,
            actor=actor,
            action="acquire",
            resource=str(task_id),
            outcome="granted",
            request_id=request_id,
        )
        lease = await fetch_lease(conn, lease_id)
        return OpResult.success(lease=lease)
