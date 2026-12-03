"""Fencing tokens against PostgreSQL: stale holders are rejected, rejections are recorded, replays are safe."""

import asyncio

import pytest

from tests.conftest import acquire, headers, new_key, submit_task, write

pytestmark = pytest.mark.db


async def test_stale_token_is_rejected_after_a_newer_grant(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 1)
    await asyncio.sleep(1.2)
    newer = (await acquire(ctx, task["id"], "worker-b", 30)).json()
    assert newer["fencing_token"] == 2

    stale = await write(ctx, task["id"], "worker-a", 1, note="paused holder resumes")
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "FENCING_TOKEN_STALE"

    current = await write(ctx, task["id"], "worker-b", 2, note="current holder")
    assert current.status_code == 201 and current.json()["outcome"] == "accepted"


async def test_rejected_stale_write_is_recorded_on_the_timeline(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 1)
    await asyncio.sleep(1.2)
    await acquire(ctx, task["id"], "worker-b", 30)
    await write(ctx, task["id"], "worker-a", 1, note="stale attempt")
    timeline = (
        await ctx.client.get(f"/api/v1/tasks/{task['id']}/timeline", headers=headers(ctx))
    ).json()
    rejected = [w for w in timeline["writes"] if w["outcome"] == "rejected"]
    assert len(rejected) == 1
    assert rejected[0]["reason"] == "FENCING_TOKEN_STALE" and rejected[0]["fencing_token"] == 1
    assert any(
        e["outcome"] == "rejected" and e["reason"] == "FENCING_TOKEN_STALE"
        for e in timeline["events"]
    )


async def test_token_never_issued_is_rejected_as_unknown(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 30)
    forged = await write(ctx, task["id"], "worker-a", 99)
    assert forged.json()["error"]["code"] == "FENCING_TOKEN_UNKNOWN"


async def test_write_after_expiry_is_refused_even_with_the_current_token(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 1)
    await asyncio.sleep(1.2)
    response = await write(ctx, task["id"], "worker-a", 1)
    assert response.json()["error"]["code"] == "LEASE_EXPIRED"


async def test_holder_mismatch_is_refused_with_the_current_token(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 30)
    response = await write(ctx, task["id"], "worker-z", 1)
    assert response.json()["error"]["code"] == "HOLDER_MISMATCH"


async def test_replaying_the_same_write_returns_the_stored_record(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 30)
    key = new_key()
    first = await write(ctx, task["id"], "worker-a", 1, note="step 1", key=key)
    replay = await write(ctx, task["id"], "worker-a", 1, note="step 1", key=key)
    assert first.status_code == 201 and replay.status_code == 200
    assert first.json()["id"] == replay.json()["id"]


async def test_same_write_key_with_a_different_body_conflicts(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 30)
    key = new_key()
    await write(ctx, task["id"], "worker-a", 1, note="step 1", key=key)
    clash = await write(ctx, task["id"], "worker-a", 1, note="different", key=key)
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


async def test_lost_response_is_unknown_outcome_and_replay_applies_once(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 30)
    key = new_key()
    lost = await write(
        ctx, task["id"], "worker-a", 1, note="charge step", key=key, drop_response=True
    )
    assert lost.status_code == 409 and lost.json()["error"]["code"] == "UNKNOWN_OUTCOME"
    replay = await write(ctx, task["id"], "worker-a", 1, note="charge step", key=key)
    assert replay.status_code == 200 and replay.json()["outcome"] == "accepted"
    timeline = (
        await ctx.client.get(f"/api/v1/tasks/{task['id']}/timeline", headers=headers(ctx))
    ).json()
    assert len([w for w in timeline["writes"] if w["note"] == "charge step"]) == 1


async def test_complete_finishes_the_task_and_later_writes_are_rejected(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 30)
    done = await write(ctx, task["id"], "worker-a", 1, kind="complete", note="finished")
    assert done.status_code == 201
    final = (await ctx.client.get(f"/api/v1/tasks/{task['id']}", headers=headers(ctx))).json()
    assert final["status"] == "completed" and final["finished_at"] is not None
    late = await write(ctx, task["id"], "worker-a", 1, note="after completion")
    assert late.json()["error"]["code"] == "TASK_FINISHED"
