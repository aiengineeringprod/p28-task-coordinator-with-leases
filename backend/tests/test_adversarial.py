"""Adversarial tests: cross-tenant access, role escalation, spoofed identity and malformed tokens."""

import pytest

from tests.conftest import acquire, headers, new_key, submit_task, write

pytestmark = pytest.mark.db


async def test_other_tenant_cannot_see_or_touch_a_task(ctx):
    task = await submit_task(ctx)
    other = {"X-API-Key": ctx.keys["other"]}
    assert (await ctx.client.get(f"/api/v1/tasks/{task['id']}", headers=other)).status_code == 404
    assert (
        await ctx.client.get(f"/api/v1/tasks/{task['id']}/timeline", headers=other)
    ).status_code == 404
    assert (await acquire_as(ctx, task["id"], "other", "intruder")).status_code == 404
    assert (
        await ctx.client.post(f"/api/v1/tasks/{task['id']}/cancel", headers=other)
    ).status_code == 404


async def test_other_tenant_token_cannot_write_into_this_task(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 30)
    response = await write_as(ctx, task["id"], "other", "worker-a", 1)
    assert response.status_code == 404


async def test_other_tenant_listing_never_contains_this_tenants_tasks(ctx):
    await submit_task(ctx, "Tenant private batch")
    listed = (
        await ctx.client.get("/api/v1/tasks?limit=100", headers={"X-API-Key": ctx.keys["other"]})
    ).json()
    assert all(t["tenant_id"] == ctx.other for t in listed)


async def test_viewer_cannot_acquire_or_write(ctx):
    task = await submit_task(ctx)
    response = await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/lease",
        json={"holder": "worker-a"},
        headers=headers(ctx, "viewer"),
    )
    assert response.status_code == 403
    assert (await write_as(ctx, task["id"], "viewer", "worker-a", 1)).status_code == 403


@pytest.mark.parametrize("holder", ["../../etc/passwd", "Worker A", "worker;drop", "UPPER"])
async def test_holder_identifiers_are_validated(ctx, holder):
    task = await submit_task(ctx)
    response = await acquire(ctx, task["id"], holder, 30)
    assert response.status_code == 422


async def test_tenant_identity_in_the_body_is_refused(ctx):
    response = await ctx.client.post(
        "/api/v1/tasks",
        json={"title": "Reconcile batch", "purpose": "Audit", "tenant_id": "other-tenant"},
        headers=headers(ctx, idempotency_key=new_key()),
    )
    assert response.status_code == 422


async def test_zero_or_negative_fencing_tokens_are_refused_before_the_database(ctx):
    task = await submit_task(ctx)
    assert (await write(ctx, task["id"], "worker-a", 0)).status_code == 422
    body = {"holder": "worker-a", "fencing_token": -1}
    response = await ctx.client.post(
        f"/api/v1/tasks/{task['id']}/lease/renew", json=body, headers=headers(ctx)
    )
    assert response.status_code == 422


async def test_sql_text_in_titles_is_stored_as_data(ctx):
    payload = "Robert'); DROP TABLE tasks;-- batch"
    task = await submit_task(ctx, payload)
    fetched = (await ctx.client.get(f"/api/v1/tasks/{task['id']}", headers=headers(ctx))).json()
    assert fetched["title"] == payload


async def test_wrong_key_cannot_read_timeline(ctx):
    task = await submit_task(ctx)
    response = await ctx.client.get(
        f"/api/v1/tasks/{task['id']}/timeline", headers={"X-API-Key": "w" * 40}
    )
    assert response.status_code == 401


async def acquire_as(ctx, task_id: str, who: str, holder: str):
    return await ctx.client.post(
        f"/api/v1/tasks/{task_id}/lease",
        json={"holder": holder},
        headers={"X-API-Key": ctx.keys[who]},
    )


async def write_as(ctx, task_id: str, who: str, holder: str, token: int):
    return await ctx.client.post(
        f"/api/v1/tasks/{task_id}/writes",
        json={"holder": holder, "fencing_token": token, "kind": "progress", "note": ""},
        headers={"X-API-Key": ctx.keys[who], "Idempotency-Key": new_key()},
    )
