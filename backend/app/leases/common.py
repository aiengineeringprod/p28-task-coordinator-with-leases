"""Shared transaction helpers for the lease operations.

Every operation locks its task row with SELECT ... FOR UPDATE, so operations on one task are
serialised. Time comes from clock_timestamp() on the database, so workers with skewed clocks
cannot extend or shorten each other's leases.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ..policy import POLICY_VERSION
from .rules import TaskState

LOCK_TASK_SQL = text("""
SELECT t.*, clock_timestamp() AS db_now
FROM tasks t
WHERE t.id = CAST(:task_id AS uuid) AND t.tenant_id = :tenant
FOR UPDATE
""")


@dataclass(frozen=True)
class OpResult:
    """Outcome of one lease operation. Rejections are committed (recorded), then raised by the service."""

    ok: bool
    code: str | None = None
    lease: dict[str, Any] | None = None
    write: dict[str, Any] | None = None
    replayed: bool = False

    @classmethod
    def success(cls, **extra: Any) -> "OpResult":
        return cls(True, None, **extra)

    @classmethod
    def fail(cls, code: str, **extra: Any) -> "OpResult":
        return cls(False, code, **extra)


async def lock_task(conn: AsyncConnection, tenant: str, task_id: UUID) -> dict[str, Any] | None:
    result = await conn.execute(LOCK_TASK_SQL, {"task_id": str(task_id), "tenant": tenant})
    row = result.mappings().first()
    return dict(row) if row is not None else None


FETCH_LEASE_SQL = text("""
SELECT id AS lease_id, task_id, holder, fencing_token, status, acquired_at, expires_at, renewals
FROM leases WHERE id = CAST(:lease_id AS uuid)
""")


async def fetch_lease(conn: AsyncConnection, lease_id: Any) -> dict[str, Any] | None:
    if lease_id is None:
        return None
    row = (await conn.execute(FETCH_LEASE_SQL, {"lease_id": str(lease_id)})).mappings().first()
    return dict(row) if row is not None else None


def state_of(row: dict[str, Any]) -> TaskState:
    return TaskState(
        status=row["status"],
        fence_counter=int(row["fence_counter"]),
        holder=row["current_holder"],
        expires_at=row["lease_expires_at"],
        renew_count=int(row["renew_count"]),
        max_renewals=int(row["max_renewals"]),
        reclaim_count=int(row["reclaim_count"]),
        max_reclaims=int(row["max_reclaims"]),
    )


async def record_event(
    conn: AsyncConnection,
    *,
    task_id: UUID,
    tenant: str,
    operation: str,
    holder: str | None,
    fencing_token: int | None,
    outcome: str,
    reason: str,
    correlation_id: str,
) -> None:
    await conn.execute(
        text("""
        INSERT INTO lease_events (task_id, tenant_id, operation, holder, fencing_token, outcome, reason, correlation_id)
        VALUES (CAST(:task_id AS uuid), :tenant, :operation, :holder, :token, :outcome, :reason, :correlation_id)"""),
        {
            "task_id": str(task_id),
            "tenant": tenant,
            "operation": operation,
            "holder": holder,
            "token": fencing_token,
            "outcome": outcome,
            "reason": reason,
            "correlation_id": correlation_id,
        },
    )


async def audit(
    conn: AsyncConnection,
    *,
    tenant: str,
    actor: str,
    action: str,
    resource: str,
    outcome: str,
    request_id: str,
) -> None:
    await conn.execute(
        text("""
        INSERT INTO audit_events (tenant_id, actor, action, resource, policy_version, outcome, request_id)
        VALUES (:tenant, :actor, :action, :resource, :policy, :outcome, :request_id)"""),
        {
            "tenant": tenant,
            "actor": actor,
            "action": action,
            "resource": resource,
            "policy": POLICY_VERSION,
            "outcome": outcome,
            "request_id": request_id,
        },
    )
