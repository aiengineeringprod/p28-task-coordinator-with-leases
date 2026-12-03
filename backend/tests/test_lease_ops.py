"""Lease lifecycle against PostgreSQL: acquire, renew, release, reclaim, sweep and cancel."""

import asyncio

import pytest

from tests.conftest import acquire, headers, submit_task

pytestmark = pytest.mark.db


async def test_acquire_grants_token_one_with_a_deadline(ctx):
    task = await submit_task(ctx)
    response = await acquire(ctx, task["id"], "worker-a", 5)
    assert response.status_code == 201
    lease = response.json()
    assert (
        lease["fencing_token"] == 1
        and lease["holder"] == "worker-a"
        and lease["status"] == "active"
    )
    assert lease["expires_at"] > lease["acquired_at"]


async def test_live_lease_refuses_a_second_holder(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 5)
    second = await acquire(ctx, task["id"], "worker-b", 5)
    assert second.status_code == 409 and second.json()["error"]["code"] == "LEASE_HELD"


async def test_release_then_acquire_issues_the_next_token(ctx):
    task = await submit_task(ctx)
    first = (await acquire(ctx, task["id"], "worker-a", 5)).json()
    released = await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/lease/release",
        json={"holder": "worker-a", "fencing_token": first["fencing_token"]},
        headers=headers(ctx),
    )
    assert released.status_code == 200 and released.json()["status"] == "pending"
    second = (await acquire(ctx, task["id"], "worker-b", 5)).json()
    assert second["fencing_token"] == 2


async def test_renew_extends_the_deadline_for_the_current_holder(ctx):
    task = await submit_task(ctx)
    lease = (await acquire(ctx, task["id"], "worker-a", 2)).json()
    renewed = await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/lease/renew",
        json={"holder": "worker-a", "fencing_token": lease["fencing_token"], "lease_seconds": 30},
        headers=headers(ctx),
    )
    assert renewed.status_code == 200
    assert renewed.json()["renewals"] == 1
    assert renewed.json()["expires_at"] > lease["expires_at"]


async def test_renew_after_expiry_is_refused(ctx):
    task = await submit_task(ctx)
    lease = (await acquire(ctx, task["id"], "worker-a", 1)).json()
    await asyncio.sleep(1.2)
    response = await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/lease/renew",
        json={"holder": "worker-a", "fencing_token": lease["fencing_token"]},
        headers=headers(ctx),
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "LEASE_EXPIRED"


async def test_renewal_budget_is_enforced(ctx):
    task = await submit_task(ctx, max_renewals=1)
    lease = (await acquire(ctx, task["id"], "worker-a", 30)).json()
    body = {"holder": "worker-a", "fencing_token": lease["fencing_token"]}
    assert (
        await ctx.client.post(
            f"/api/v1/tasks/{task['id']}/lease/renew", json=body, headers=headers(ctx)
        )
    ).status_code == 200
    spent = await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/lease/renew", json=body, headers=headers(ctx)
    )
    assert spent.json()["error"]["code"] == "RENEW_BUDGET_EXHAUSTED"


async def test_expired_lease_is_reclaimed_automatically_on_acquire(ctx):
    task = await submit_task(ctx, max_reclaims=2)
    await acquire(ctx, task["id"], "worker-a", 1)
    await asyncio.sleep(1.2)
    second = await acquire(ctx, task["id"], "worker-b", 5)
    assert second.status_code == 201 and second.json()["fencing_token"] == 2
    timeline = (
        await ctx.client.get(f"/api/v1/tasks/{task['id']}/timeline", headers=headers(ctx))
    ).json()
    reclaims = [e for e in timeline["events"] if e["operation"] == "reclaim"]
    assert (
        len(reclaims) == 1
        and reclaims[0]["outcome"] == "reclaimed"
        and reclaims[0]["reason"] == "LEASE_EXPIRED"
    )
    assert timeline["task"]["reclaim_count"] == 1


async def test_operator_reclaim_refuses_a_live_lease(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 30)
    response = await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/lease/reclaim", headers=headers(ctx)
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "LEASE_NOT_EXPIRED"


async def test_reclaim_limit_fails_the_task_instead_of_looping(ctx):
    task = await submit_task(ctx, max_reclaims=0)
    await acquire(ctx, task["id"], "worker-a", 1)
    await asyncio.sleep(1.2)
    response = await acquire(ctx, task["id"], "worker-b", 5)
    assert (
        response.status_code == 409 and response.json()["error"]["code"] == "RECLAIM_LIMIT_REACHED"
    )
    final = (await ctx.client.get(f"/api/v1/tasks/{task['id']}", headers=headers(ctx))).json()
    assert final["status"] == "failed" and final["error_code"] == "RECLAIM_LIMIT_REACHED"


async def test_sweep_reclaims_only_expired_leases(ctx):
    expired = await submit_task(ctx, "Expiring batch one", max_reclaims=2)
    live = await submit_task(ctx, "Live batch two", max_reclaims=2)
    await acquire(ctx, expired["id"], "worker-a", 1)
    await acquire(ctx, live["id"], "worker-b", 60)
    await asyncio.sleep(1.2)
    swept = (await ctx.client.post("/api/v1/leases/sweep", headers=headers(ctx))).json()
    assert swept["reclaimed"] == 1 and swept["task_ids"] == [expired["id"]]
    still = (await ctx.client.get(f"/api/v1/tasks/{live['id']}", headers=headers(ctx))).json()
    assert still["status"] == "leased"


async def test_cancel_ends_the_lease_and_blocks_later_writes(ctx):
    task = await submit_task(ctx)
    lease = (await acquire(ctx, task["id"], "worker-a", 30)).json()
    cancelled = await ctx.client.post(f"/api/v1/tasks/{task['id']}/cancel", headers=headers(ctx))
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    write = await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/writes",
        json={
            "holder": "worker-a",
            "fencing_token": lease["fencing_token"],
            "kind": "progress",
            "note": "late",
        },
        headers=headers(ctx, idempotency_key="cancel-late-write-1"),
    )
    assert write.status_code == 409 and write.json()["error"]["code"] == "TASK_FINISHED"


async def test_timeline_records_each_operation_in_order(ctx):
    task = await submit_task(ctx)
    lease = (await acquire(ctx, task["id"], "worker-a", 30)).json()
    await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/lease/renew",
        json={"holder": "worker-a", "fencing_token": lease["fencing_token"]},
        headers=headers(ctx),
    )
    await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/lease/release",
        json={"holder": "worker-a", "fencing_token": lease["fencing_token"]},
        headers=headers(ctx),
    )
    timeline = (
        await ctx.client.get(f"/api/v1/tasks/{task['id']}/timeline", headers=headers(ctx))
    ).json()
    assert [e["operation"] for e in timeline["events"]] == ["acquire", "renew", "release"]
    assert all(e["correlation_id"] for e in timeline["events"])


@pytest.mark.parametrize("path", ["lease/renew", "lease/release"])
async def test_unknown_task_on_lease_routes_is_404(ctx, path):
    response = await ctx.client.post(
        f"/api/v1/tasks/00000000-0000-4000-8000-000000000001/{path}",
        json={"holder": "worker-a", "fencing_token": 1},
        headers=headers(ctx),
    )
    assert response.status_code == 404
