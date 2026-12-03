"""Concurrency tests: renewal races, acquire races and reclaim-versus-acquire races.

Each test drives real concurrent transactions. The invariants checked are the ones that must
hold whatever the interleaving: one grant per token, monotonic tokens, a renew only from the
current token, and one stored record per idempotency key.
"""

import asyncio
import uuid

import pytest
from sqlalchemy import text

from app import service
from app.contracts import Principal, WriteCreate
from tests.conftest import acquire, headers, new_key, submit_task

pytestmark = pytest.mark.db


def principal(ctx) -> Principal:
    return Principal(tenant_id=ctx.tenant, caller_id="engineer-one", role="operator")


async def timeline_rows(ctx, task_id: str) -> list[dict]:
    body = (await ctx.client.get(f"/api/v1/tasks/{task_id}/timeline", headers=headers(ctx))).json()
    return body["events"]


async def test_concurrent_acquires_grant_exactly_one_lease(ctx):
    task = await submit_task(ctx)
    responses = await asyncio.gather(
        *(acquire(ctx, task["id"], f"worker-{i}", 30) for i in range(8))
    )
    codes = sorted(r.status_code for r in responses)
    assert codes.count(201) == 1 and codes.count(409) == 7
    assert all(r.json()["error"]["code"] == "LEASE_HELD" for r in responses if r.status_code == 409)


async def test_renewals_racing_expiry_keep_tokens_consistent(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 1)
    await asyncio.sleep(0.8)
    # Renewals and a reclaim-then-acquire race on the same row lock.
    contenders = [
        service.run_renew(
            ctx.engine, principal(ctx), uuid.UUID(task["id"]), "worker-a", 1, 1, f"r{i}"
        )
        for i in range(5)
    ]
    contenders.append(
        service.run_acquire(
            ctx.engine, ctx.settings, principal(ctx), uuid.UUID(task["id"]), "worker-b", 30, "acq"
        )
    )
    results = await asyncio.gather(*contenders)
    renewed = [r for r in results[:5] if r.ok]
    assert all(r.code in {"LEASE_EXPIRED", "FENCING_TOKEN_STALE", None} for r in results[:5])
    events = await timeline_rows(ctx, task["id"])
    # Invariant: every renewal in the timeline carries the token that was current at that point.
    current = 0
    for event in events:
        if event["operation"] == "acquire" and event["outcome"] == "granted":
            assert event["fencing_token"] == current + 1
            current = event["fencing_token"]
        if event["operation"] == "renew" and event["outcome"] == "renewed":
            assert event["fencing_token"] == current
    assert len(renewed) <= 5


async def test_reclaim_and_acquire_race_never_duplicates_a_token(ctx):
    task = await submit_task(ctx, max_reclaims=5)
    await acquire(ctx, task["id"], "worker-0", 1)
    await asyncio.sleep(1.2)
    tid = uuid.UUID(task["id"])
    results = await asyncio.gather(
        *(
            service.run_acquire(
                ctx.engine, ctx.settings, principal(ctx), tid, f"worker-{i}", 30, f"a{i}"
            )
            for i in range(1, 5)
        ),
        *(service.run_reclaim(ctx.engine, principal(ctx), tid, f"c{i}") for i in range(3)),
    )
    granted = [r.lease["fencing_token"] for r in results if r.ok and r.lease is not None]
    assert len(granted) == len(set(granted)) == 1  # exactly one new holder after the expiry
    async with ctx.engine.connect() as conn:
        tokens = (
            (
                await conn.execute(
                    text("SELECT fencing_token FROM leases WHERE task_id = CAST(:t AS uuid)"),
                    {"t": task["id"]},
                )
            )
            .scalars()
            .all()
        )
        counter = (
            await conn.execute(
                text("SELECT fence_counter FROM tasks WHERE id = CAST(:t AS uuid)"),
                {"t": task["id"]},
            )
        ).scalar_one()
        active = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM leases WHERE task_id = CAST(:t AS uuid) AND status = 'active'"
                ),
                {"t": task["id"]},
            )
        ).scalar_one()
    assert len(tokens) == len(set(tokens)) == counter == 2
    assert active == 1


async def test_identical_concurrent_writes_are_applied_once(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 30)
    key = new_key()
    body = WriteCreate(holder="worker-a", fencing_token=1, kind="progress", note="same step")
    results = await asyncio.gather(
        *(
            service.run_write(ctx.engine, principal(ctx), uuid.UUID(task["id"]), body, key, f"w{i}")
            for i in range(6)
        )
    )
    assert all(r.ok for r in results)
    assert len({r.write["id"] for r in results}) == 1
    assert sum(1 for r in results if r.replayed) == 5
    async with ctx.engine.connect() as conn:
        stored = (
            await conn.execute(
                text("SELECT count(*) FROM fenced_writes WHERE task_id = CAST(:t AS uuid)"),
                {"t": task["id"]},
            )
        ).scalar_one()
    assert stored == 1


async def test_many_tasks_in_parallel_stay_independent(ctx):
    tasks = [await submit_task(ctx, f"Parallel batch {i}") for i in range(4)]
    results = await asyncio.gather(*(acquire(ctx, t["id"], "worker-a", 30) for t in tasks))
    assert all(r.status_code == 201 for r in results)
    assert all(r.json()["fencing_token"] == 1 for r in results)
