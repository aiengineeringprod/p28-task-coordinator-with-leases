"""Replayable scenarios: every fixture runs through the real lease operations and produces its expected code."""

import pytest

from app.scenarios import load_scenarios
from tests.conftest import headers

pytestmark = pytest.mark.db

NAMES = [s["name"] for s in load_scenarios()["scenarios"]]


@pytest.mark.parametrize("name", NAMES)
async def test_scenario_produces_its_expected_code(ctx, name):
    expected = next(s["expected_codes"] for s in load_scenarios()["scenarios"] if s["name"] == name)
    response = await ctx.client.post(f"/api/v1/scenarios/{name}/run", headers=headers(ctx))
    assert response.status_code == 200, response.text
    body = response.json()
    codes = {step["code"] for step in body["steps"] if step["code"]}
    assert set(expected) <= codes
    assert body["timeline"]["events"], "scenario must leave a timeline"


async def test_stale_scenario_timeline_shows_the_rejected_write(ctx):
    body = (
        await ctx.client.post(
            "/api/v1/scenarios/stale-holder-after-pause/run", headers=headers(ctx)
        )
    ).json()
    rejected = [w for w in body["timeline"]["writes"] if w["outcome"] == "rejected"]
    assert rejected and rejected[0]["fencing_token"] == 1


async def test_viewer_cannot_run_a_scenario(ctx):
    response = await ctx.client.post(
        "/api/v1/scenarios/live-lease-blocks-second-holder/run", headers=headers(ctx, "viewer")
    )
    assert response.status_code == 403


async def test_unknown_scenario_is_404(ctx):
    response = await ctx.client.post("/api/v1/scenarios/not-real/run", headers=headers(ctx))
    assert response.status_code == 404
