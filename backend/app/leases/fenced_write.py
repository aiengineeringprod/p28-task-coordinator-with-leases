"""Fenced write: the only way a holder changes task state. Every write carries its fencing token.

The gate runs under the task lock, so a write and a reclaim cannot interleave. Accepted writes
and rejected writes are both recorded: rejected stale writes are the evidence a reviewer needs.

Writes are idempotent per (task, Idempotency-Key). Replaying the same body returns the stored
record; replaying a different body under the same key is IDEMPOTENCY_CONFLICT.
"""

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from .common import OpResult, audit, fetch_lease, lock_task, record_event, state_of
from .rules import decide_write

INSERT_WRITE_SQL = text("""
INSERT INTO fenced_writes (id, task_id, tenant_id, holder, fencing_token, kind, outcome, reason, note,
                           idempotency_key, request_fingerprint, correlation_id)
VALUES (CAST(:id AS uuid), CAST(:task_id AS uuid), :tenant, :holder, :token, :kind, :outcome, :reason, :note,
        :idem, :fingerprint, :correlation_id)
RETURNING id, task_id, holder, fencing_token, kind, outcome, reason, note, request_fingerprint, created_at AS at
""")

COMPLETE_TASK_SQL = text("""
UPDATE tasks
SET status = 'completed', finished_at = clock_timestamp(), updated_at = now()
WHERE id = CAST(:task_id AS uuid)
""")

COMPLETE_LEASE_SQL = text("""
UPDATE leases
SET status = 'completed', ended_at = clock_timestamp(), end_reason = 'COMPLETED'
WHERE id = CAST(:lease_id AS uuid)
""")

FIND_WRITE_SQL = text("""
SELECT id, task_id, holder, fencing_token, kind, outcome, reason, note, request_fingerprint, created_at AS at
FROM fenced_writes
WHERE tenant_id = :tenant AND task_id = CAST(:task_id AS uuid) AND idempotency_key = :idem
""")


def _view(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k != "request_fingerprint"}


async def fenced_write(
    engine: AsyncEngine,
    *,
    tenant: str,
    task_id: UUID,
    holder: str,
    fencing_token: int,
    kind: str,
    note: str,
    idempotency_key: str,
    fingerprint: str,
    drop_response: bool,
    correlation_id: str,
    actor: str,
    request_id: str,
) -> OpResult:
    async with engine.begin() as conn:
        row = await lock_task(conn, tenant, task_id)
        if row is None:
            return OpResult.fail("TASK_NOT_FOUND")

        prior = (
            (
                await conn.execute(
                    FIND_WRITE_SQL,
                    {"tenant": tenant, "task_id": str(task_id), "idem": idempotency_key},
                )
            )
            .mappings()
            .first()
        )
        if prior is not None:
            if prior["request_fingerprint"] != fingerprint:
                return OpResult.fail("IDEMPOTENCY_CONFLICT")
            stored = _view(dict(prior))
            if stored["outcome"] == "accepted":
                return OpResult.success(write=stored, replayed=True)
            return OpResult.fail(stored["reason"], write=stored, replayed=True)

        decision = decide_write(state_of(row), row["db_now"], holder, fencing_token)
        allowed = decision.allowed
        written = (
            (
                await conn.execute(
                    INSERT_WRITE_SQL,
                    {
                        "id": str(uuid4()),
                        "task_id": str(task_id),
                        "tenant": tenant,
                        "holder": holder,
                        "token": fencing_token,
                        "kind": kind,
                        "outcome": "accepted" if allowed else "rejected",
                        "reason": "" if allowed else (decision.code or ""),
                        "note": note,
                        "idem": idempotency_key,
                        "fingerprint": fingerprint,
                        "correlation_id": correlation_id,
                    },
                )
            )
            .mappings()
            .one()
        )
        write = _view(dict(written))
        await record_event(
            conn,
            task_id=task_id,
            tenant=tenant,
            operation="complete" if kind == "complete" else "write",
            holder=holder,
            fencing_token=fencing_token,
            outcome="accepted" if allowed else "rejected",
            reason="" if allowed else (decision.code or ""),
            correlation_id=correlation_id,
        )
        await audit(
            conn,
            tenant=tenant,
            actor=actor,
            action="write",
            resource=str(task_id),
            outcome="accepted" if allowed else f"rejected:{decision.code}",
            request_id=request_id,
        )
        if not allowed:
            return OpResult.fail(decision.code or "NO_ACTIVE_LEASE", write=write)

        if kind == "complete":
            await conn.execute(COMPLETE_TASK_SQL, {"task_id": str(task_id)})
            await conn.execute(COMPLETE_LEASE_SQL, {"lease_id": str(row["current_lease_id"])})
        lease = await fetch_lease(conn, row["current_lease_id"])
        if drop_response:
            # The write is committed; only the response is lost. The client replays the same key.
            return OpResult.fail("UNKNOWN_OUTCOME", write=write, lease=lease)
        return OpResult.success(write=write, lease=lease)
