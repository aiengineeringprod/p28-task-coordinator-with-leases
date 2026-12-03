"""Release: the holder gives the task back voluntarily, so another worker can acquire it at once.

Release uses the same gate as a write: latest token, active and unexpired lease, matching holder.
A stale holder cannot release a lease that now belongs to someone else.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from .common import OpResult, audit, lock_task, record_event, state_of
from .rules import decide_holder_action

RELEASE_TASK_SQL = text("""
UPDATE tasks
SET status = 'pending',
    current_holder = NULL,
    current_lease_id = NULL,
    lease_expires_at = NULL,
    updated_at = now()
WHERE id = CAST(:task_id AS uuid)
""")

END_LEASE_SQL = text("""
UPDATE leases
SET status = 'released', ended_at = clock_timestamp(), end_reason = 'RELEASED'
WHERE id = CAST(:lease_id AS uuid)
""")


async def release(
    engine: AsyncEngine,
    *,
    tenant: str,
    task_id: UUID,
    holder: str,
    fencing_token: int,
    correlation_id: str,
    actor: str,
    request_id: str,
) -> OpResult:
    async with engine.begin() as conn:
        row = await lock_task(conn, tenant, task_id)
        if row is None:
            return OpResult.fail("TASK_NOT_FOUND")

        decision = decide_holder_action(state_of(row), row["db_now"], holder, fencing_token)
        if not decision.allowed:
            await record_event(
                conn,
                task_id=task_id,
                tenant=tenant,
                operation="release",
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
                action="release",
                resource=str(task_id),
                outcome=f"rejected:{decision.code}",
                request_id=request_id,
            )
            return OpResult.fail(decision.code or "NO_ACTIVE_LEASE")

        await conn.execute(RELEASE_TASK_SQL, {"task_id": str(task_id)})
        await conn.execute(END_LEASE_SQL, {"lease_id": str(row["current_lease_id"])})
        await record_event(
            conn,
            task_id=task_id,
            tenant=tenant,
            operation="release",
            holder=holder,
            fencing_token=fencing_token,
            outcome="released",
            reason="",
            correlation_id=correlation_id,
        )
        await audit(
            conn,
            tenant=tenant,
            actor=actor,
            action="release",
            resource=str(task_id),
            outcome="released",
            request_id=request_id,
        )
        return OpResult.success()
