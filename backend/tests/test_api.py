"""API contract tests against PostgreSQL: auth, roles, idempotency, error envelope and OpenAPI."""

import pytest

from tests.conftest import acquire, headers, new_key, submit_task

pytestmark = pytest.mark.db


async def test_missing_or_unknown_key_is_401(ctx):
    assert (await ctx.client.get("/api/v1/session")).status_code == 401
    bad = await ctx.client.get("/api/v1/session", headers={"X-API-Key": "x" * 40})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"


async def test_session_reports_tenant_and_role(ctx):
    body = (await ctx.client.get("/api/v1/session", headers=headers(ctx, "viewer"))).json()
    assert body["tenant_id"] == ctx.tenant and body["role"] == "viewer"


async def test_viewer_cannot_submit(ctx):
    response = await ctx.client.post(
        "/api/v1/tasks",
        json={"title": "Reconcile batch", "purpose": "Audit"},
        headers=headers(ctx, "viewer", new_key()),
    )
    assert response.status_code == 403 and response.json()["error"]["code"] == "FORBIDDEN_ROLE"


async def test_submit_is_201_then_200_on_identical_replay(ctx):
    key = new_key()
    body = {"title": "Reconcile batch", "purpose": "Audit"}
    first = await ctx.client.post(
        "/api/v1/tasks", json=body, headers=headers(ctx, idempotency_key=key)
    )
    replay = await ctx.client.post(
        "/api/v1/tasks", json=body, headers=headers(ctx, idempotency_key=key)
    )
    assert first.status_code == 201 and replay.status_code == 200
    assert first.json()["id"] == replay.json()["id"]


async def test_same_key_with_different_body_is_409(ctx):
    key = new_key()
    await ctx.client.post(
        "/api/v1/tasks",
        json={"title": "Batch one", "purpose": "Audit"},
        headers=headers(ctx, idempotency_key=key),
    )
    clash = await ctx.client.post(
        "/api/v1/tasks",
        json={"title": "Batch two", "purpose": "Audit"},
        headers=headers(ctx, idempotency_key=key),
    )
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


async def test_validation_error_names_fields_but_never_echoes_values(ctx):
    response = await ctx.client.post(
        "/api/v1/tasks",
        json={"title": "ab", "purpose": "Audit", "secret_value": "do-not-echo"},
        headers=headers(ctx, idempotency_key=new_key()),
    )
    assert response.status_code == 422
    envelope = response.json()
    assert envelope["error"]["code"] == "VALIDATION_FAILED"
    assert "title" in envelope["error"]["message"]
    assert "do-not-echo" not in response.text and envelope["request_id"]


async def test_unknown_task_is_404_and_malformed_id_is_422(ctx):
    missing = await ctx.client.get(
        "/api/v1/tasks/00000000-0000-4000-8000-000000000000", headers=headers(ctx)
    )
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "TASK_NOT_FOUND"
    malformed = await ctx.client.get("/api/v1/tasks/not-a-uuid", headers=headers(ctx))
    assert malformed.status_code == 422


async def test_list_filters_by_status(ctx):
    await submit_task(ctx, "Filter target batch")
    pending = await ctx.client.get("/api/v1/tasks?status=pending&limit=5", headers=headers(ctx))
    assert pending.status_code == 200 and all(t["status"] == "pending" for t in pending.json())
    bad = await ctx.client.get("/api/v1/tasks?status=exploded", headers=headers(ctx))
    assert bad.status_code == 422


async def test_snapshot_and_metrics_have_declared_shape(ctx):
    task = await submit_task(ctx)
    await acquire(ctx, task["id"], "worker-a", 5)
    snap = (await ctx.client.get("/api/v1/coordinator/snapshot", headers=headers(ctx))).json()
    assert snap["active_leases"] == 1 and snap["counts_by_status"]["leased"] == 1
    assert snap["tasks"][0]["id"] == task["id"]
    metrics = (await ctx.client.get("/api/v1/coordinator/metrics", headers=headers(ctx))).json()
    assert metrics["operations"]["acquire"]["granted"] == 1


async def test_health_ready_and_prometheus_metrics(ctx):
    assert (await ctx.client.get("/health/ready")).json() == {"status": "ready"}
    metrics = await ctx.client.get("/metrics")
    assert metrics.status_code == 200 and "p28_active_leases" in metrics.text


async def test_openapi_documents_every_operation_with_summaries_and_tags(ctx):
    spec = (await ctx.client.get("/openapi.json")).json()
    assert spec["info"]["title"].startswith("P28")
    operations = [(p, m, op) for p, methods in spec["paths"].items() for m, op in methods.items()]
    assert len(operations) >= 20
    for path, method, op in operations:
        assert op.get("summary"), (method, path)
        assert op.get("tags"), (method, path)
    assert "/api/v1/tasks/{task_id}/writes" in spec["paths"]
