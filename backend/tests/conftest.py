"""Shared fixtures. Database tests need TEST_DATABASE_URL pointing at a database named p28_test*.

Pure unit tests (rules, contracts, policy, knowledge) run without a database.
"""

import asyncio
import os
import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.config import Settings
from app.contracts import Principal
from app.db import create_engine, schema_statements
from app.main import create_app
from app.store import Store

TEST_DB = os.getenv("TEST_DATABASE_URL")


def require_db() -> str:
    if not TEST_DB:
        pytest.skip("TEST_DATABASE_URL not set; database-backed test skipped")
    if "p28_test" not in TEST_DB:
        raise RuntimeError("TEST_DATABASE_URL must name a database starting with p28_test")
    return TEST_DB


@pytest.fixture(scope="session")
def schema_ready() -> str:
    url = require_db()

    async def init() -> None:
        engine = create_engine(url)
        async with engine.begin() as conn:
            for statement in schema_statements():
                await conn.execute(text(statement))
        await engine.dispose()

    asyncio.run(init())
    return url


def new_key() -> str:
    return "k-" + uuid.uuid4().hex + uuid.uuid4().hex


@pytest.fixture
def tenant() -> str:
    return f"tenant-{uuid.uuid4().hex[:12]}"


def make_settings(tenant: str, other: str, url: str) -> SimpleNamespace:
    keys = {
        "operator": new_key(),
        "viewer": new_key(),
        "other": new_key(),
    }
    auth = {
        keys["operator"]: Principal(tenant_id=tenant, caller_id="engineer-one", role="operator"),
        keys["viewer"]: Principal(tenant_id=tenant, caller_id="auditor-one", role="viewer"),
        keys["other"]: Principal(tenant_id=other, caller_id="engineer-two", role="operator"),
    }
    settings = Settings(
        database_url=url,
        auth_keys=auth,
        default_lease_seconds=10,
        min_lease_seconds=1,
        max_lease_seconds=120,
    )
    return SimpleNamespace(settings=settings, keys=keys, tenant=tenant, other=other)


@pytest_asyncio.fixture
async def ctx(schema_ready, tenant):
    other = f"other-{uuid.uuid4().hex[:10]}"
    env = make_settings(tenant, other, schema_ready)
    app = create_app(env.settings)
    engine = create_engine(schema_ready)
    app.state.settings = env.settings
    app.state.engine = engine
    app.state.store = Store(engine)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        env.client = client
        env.engine = engine
        env.app = app
        env.store = app.state.store
        env.principal = Principal(tenant_id=tenant, caller_id="engineer-one", role="operator")
        yield env
    await engine.dispose()


def headers(
    env: SimpleNamespace, who: str = "operator", idempotency_key: str | None = None
) -> dict[str, str]:
    result = {"X-API-Key": env.keys[who]}
    if idempotency_key:
        result["Idempotency-Key"] = idempotency_key
    return result


async def submit_task(
    env: SimpleNamespace, title: str = "Reconcile invoice batch 7", **extra
) -> dict:
    body = {"title": title, "purpose": "Month-end reconciliation", "lease_seconds": 10, **extra}
    response = await env.client.post(
        "/api/v1/tasks", json=body, headers=headers(env, idempotency_key=new_key())
    )
    assert response.status_code == 201, response.text
    return response.json()


async def acquire(
    env: SimpleNamespace, task_id: str, holder: str, lease_seconds: int | None = None
):
    body: dict = {"holder": holder}
    if lease_seconds is not None:
        body["lease_seconds"] = lease_seconds
    return await env.client.post(f"/api/v1/tasks/{task_id}/lease", json=body, headers=headers(env))


async def write(
    env: SimpleNamespace,
    task_id: str,
    holder: str,
    token: int,
    kind: str = "progress",
    note: str = "",
    key: str | None = None,
    drop_response: bool = False,
):
    body = {
        "holder": holder,
        "fencing_token": token,
        "kind": kind,
        "note": note,
        "drop_response": drop_response,
    }
    return await env.client.post(
        f"/api/v1/tasks/{task_id}/writes",
        json=body,
        headers=headers(env, idempotency_key=key or new_key()),
    )
