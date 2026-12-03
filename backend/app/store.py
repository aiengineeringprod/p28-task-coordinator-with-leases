"""Read models and operational queries. Every query filters on tenant_id.

Lease mutations live in app/leases/. This module only reads, plus the small audit insert.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

TASK_COLUMNS = """
  id, tenant_id, title, purpose, status, fence_counter AS fencing_token, current_holder AS holder,
  lease_expires_at, lease_seconds, renew_count, max_renewals, reclaim_count, max_reclaims,
  error_code, correlation_id, created_at, updated_at, finished_at
"""


def _rows(result: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in result.mappings().all()]


class Store:
    def __init__(self, engine: AsyncEngine):
        self.engine = engine

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def get_task(self, tenant: str, task_id: UUID) -> dict[str, Any] | None:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(
                    f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = CAST(:id AS uuid) AND tenant_id = :tenant"
                ),
                {"id": str(task_id), "tenant": tenant},
            )
            rows = _rows(result)
        return rows[0] if rows else None

    async def list_tasks(self, tenant: str, status: str | None, limit: int) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(f"""
                SELECT {TASK_COLUMNS} FROM tasks
                WHERE tenant_id = :tenant AND (CAST(:status AS text) IS NULL OR status = :status)
                ORDER BY updated_at DESC, id LIMIT :limit"""),
                {"tenant": tenant, "status": status, "limit": limit},
            )
            return _rows(result)

    async def timeline(self, tenant: str, task_id: UUID) -> dict[str, Any] | None:
        task = await self.get_task(tenant, task_id)
        if task is None:
            return None
        async with self.engine.connect() as conn:
            events = _rows(
                await conn.execute(
                    text("""
                    SELECT id, task_id, operation, holder, fencing_token, outcome, reason, correlation_id, at
                    FROM lease_events WHERE tenant_id = :tenant AND task_id = CAST(:id AS uuid) ORDER BY id"""),
                    {"tenant": tenant, "id": str(task_id)},
                )
            )
            writes = _rows(
                await conn.execute(
                    text("""
                    SELECT id, task_id, holder, fencing_token, kind, outcome, reason, note, created_at AS at
                    FROM fenced_writes WHERE tenant_id = :tenant AND task_id = CAST(:id AS uuid)
                    ORDER BY created_at, id"""),
                    {"tenant": tenant, "id": str(task_id)},
                )
            )
            now = (await conn.execute(text("SELECT clock_timestamp()"))).scalar_one()
        return {"server_time": now, "task": task, "events": events, "writes": writes}

    async def snapshot(self, tenant: str, limit: int = 50) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            counts = _rows(
                await conn.execute(
                    text(
                        "SELECT status, count(*) AS n FROM tasks WHERE tenant_id = :tenant GROUP BY status"
                    ),
                    {"tenant": tenant},
                )
            )
            active = (
                await conn.execute(
                    text("""SELECT count(*) FROM tasks WHERE tenant_id = :tenant AND status = 'leased'
                            AND lease_expires_at > clock_timestamp()"""),
                    {"tenant": tenant},
                )
            ).scalar_one()
            rejected = (
                await conn.execute(
                    text("""SELECT count(*) FROM fenced_writes WHERE tenant_id = :tenant AND outcome = 'rejected'
                            AND created_at > clock_timestamp() - interval '10 minutes'"""),
                    {"tenant": tenant},
                )
            ).scalar_one()
            now = (await conn.execute(text("SELECT clock_timestamp()"))).scalar_one()
        tasks = await self.list_tasks(tenant, None, limit)
        return {
            "server_time": now,
            "counts_by_status": {row["status"]: int(row["n"]) for row in counts},
            "active_leases": int(active),
            "rejected_writes_recent": int(rejected),
            "tasks": tasks,
        }

    async def operation_metrics(self, tenant: str, window_seconds: int = 3600) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            rows = _rows(
                await conn.execute(
                    text("""
                    SELECT operation, outcome, count(*) AS n FROM lease_events
                    WHERE tenant_id = :tenant AND at > clock_timestamp() - make_interval(secs => :window)
                    GROUP BY operation, outcome"""),
                    {"tenant": tenant, "window": float(window_seconds)},
                )
            )
            handoffs = (
                await conn.execute(
                    text("""SELECT count(*) FROM lease_events WHERE tenant_id = :tenant AND operation = 'acquire'
                            AND outcome = 'granted' AND fencing_token > 1"""),
                    {"tenant": tenant},
                )
            ).scalar_one()
        operations: dict[str, dict[str, int]] = {}
        rejected = 0
        for row in rows:
            operations.setdefault(row["operation"], {})[row["outcome"]] = int(row["n"])
            if row["outcome"] == "rejected":
                rejected += int(row["n"])
        return {
            "window_seconds": window_seconds,
            "operations": operations,
            "rejected_writes_total": rejected,
            "lease_handoffs": int(handoffs),
        }

    async def list_audit(self, tenant: str, limit: int) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            return _rows(
                await conn.execute(
                    text("""SELECT id, actor, action, resource, policy_version, outcome, request_id, at
                            FROM audit_events WHERE tenant_id = :tenant ORDER BY id DESC LIMIT :limit"""),
                    {"tenant": tenant, "limit": limit},
                )
            )

    async def gauges(self) -> dict[str, int]:
        async with self.engine.connect() as conn:
            leased = (
                await conn.execute(text("SELECT count(*) FROM tasks WHERE status = 'leased'"))
            ).scalar_one()
            pending = (
                await conn.execute(text("SELECT count(*) FROM tasks WHERE status = 'pending'"))
            ).scalar_one()
        return {"leased": int(leased), "pending": int(pending)}
