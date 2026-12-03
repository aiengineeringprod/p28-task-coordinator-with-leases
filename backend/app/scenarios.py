"""Replayable scenarios. A scenario is data in fixtures/scenarios.json, run through the same
lease operations the API exposes. No model, no randomness: the same file gives the same result.
"""

import asyncio
import json
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from .contracts import Principal, ScenarioRun, ScenarioStepResult, TaskCreate, WriteCreate
from .errors import DomainError
from .leases.common import OpResult
from .service import run_acquire, run_reclaim, run_release, run_renew, run_write, submit_task
from .store import Store

MAX_SLEEP_SECONDS = 3.0
ALLOWED_OPS = frozenset({"acquire", "renew", "release", "reclaim", "write", "sleep"})


def _fixture_path() -> Path:
    here = Path(__file__).resolve()
    for candidate in (
        here.parents[2] / "fixtures" / "scenarios.json",
        here.parents[1] / "fixtures" / "scenarios.json",
    ):
        if candidate.exists():
            return candidate
    raise FileNotFoundError("fixtures/scenarios.json not found")


@lru_cache(maxsize=1)
def load_scenarios() -> dict[str, Any]:
    return json.loads(_fixture_path().read_text(encoding="utf-8"))


def scenario_by_name(name: str) -> dict[str, Any]:
    for scenario in load_scenarios()["scenarios"]:
        if scenario["name"] == name:
            return scenario
    raise DomainError(404, "SCENARIO_NOT_FOUND", "That scenario is not in the fixture set")


async def run_scenario(
    engine,
    store: Store,
    settings: Any,
    principal: Principal,
    name: str,
    request_id: str,
) -> ScenarioRun:
    scenario = scenario_by_name(name)
    task_spec = scenario["task"]
    body = TaskCreate(
        title=f"Scenario {name}",
        purpose="Replayable fixture run",
        lease_seconds=10,
        max_renewals=task_spec["max_renewals"],
        max_reclaims=task_spec["max_reclaims"],
    )
    task, _ = await submit_task(
        engine, store, settings, principal, body, f"scenario-{name}-{uuid4()}", request_id
    )
    task_id = UUID(str(task["id"]))
    tokens: dict[str, int] = {}
    results: list[ScenarioStepResult] = []

    for index, step in enumerate(scenario["steps"]):
        op = step["op"]
        if op not in ALLOWED_OPS:
            raise DomainError(422, "SCENARIO_INVALID", "Scenario step is not in the vocabulary")
        if op == "sleep":
            await asyncio.sleep(min(float(step["seconds"]), MAX_SLEEP_SECONDS))
            results.append(
                ScenarioStepResult(
                    index=index, op=op, holder=None, outcome="ok", code=None, fencing_token=None
                )
            )
            continue
        holder = step.get("holder")
        token = tokens.get(step.get("token_of", "")) if "token_of" in step else None
        result = await _run_step(
            engine, settings, principal, task_id, step, holder, token, request_id
        )
        if op == "acquire" and result.ok and result.lease is not None:
            tokens[step["as"]] = int(result.lease["fencing_token"])
        results.append(
            ScenarioStepResult(
                index=index,
                op=op,
                holder=holder,
                outcome="ok" if result.ok else "rejected",
                code=result.code,
                fencing_token=token if token is not None else _token_of(result),
            )
        )

    timeline = await store.timeline(principal.tenant_id, task_id)
    assert timeline is not None
    return ScenarioRun(scenario=name, task_id=task_id, steps=results, timeline=timeline)


def _token_of(result: OpResult) -> int | None:
    if result.lease is not None:
        return int(result.lease["fencing_token"])
    if result.write is not None:
        return int(result.write["fencing_token"])
    return None


async def _run_step(
    engine, settings, principal, task_id, step, holder, token, request_id
) -> OpResult:
    op = step["op"]
    if op == "acquire":
        return await run_acquire(
            engine, settings, principal, task_id, holder, step.get("lease_seconds"), request_id
        )
    if op == "renew":
        return await run_renew(engine, principal, task_id, holder, token or 0, None, request_id)
    if op == "release":
        return await run_release(engine, principal, task_id, holder, token or 0, request_id)
    if op == "reclaim":
        return await run_reclaim(engine, principal, task_id, request_id)
    write = WriteCreate(
        holder=holder,
        fencing_token=token or 1,
        kind=step.get("kind", "progress"),
        note=step.get("note", ""),
        drop_response=bool(step.get("drop_response", False)),
    )
    key = f"{task_id}-{step.get('key', 'step-' + str(uuid4()))}"
    return await run_write(engine, principal, task_id, write, key, request_id)
