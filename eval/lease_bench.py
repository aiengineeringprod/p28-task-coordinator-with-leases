"""Declared-workload latency benchmark for the lease coordinator.

Workload (fixed, repeatable):
  - 20 tasks, each taken through acquire -> 3 renewals -> progress write -> complete.
  - 8 concurrent workers share the tasks; every worker operates only on its own grants.
  - Each task uses a 30-second lease, so no expiry occurs during the run.

Run against a live API:
  P28_API=http://127.0.0.1:8228 P28_OPERATOR_KEY=... python eval/lease_bench.py
Writes eval/results.json beside this file. Latency is measured client-side in milliseconds.
"""

import asyncio
import json
import os
import statistics
import time
import uuid
from pathlib import Path

import httpx

API = os.getenv("P28_API", "http://127.0.0.1:8228")
KEY = os.environ["P28_OPERATOR_KEY"]
TASKS = 20
WORKERS = 8
RENEWALS = 3
OUT = Path(__file__).with_name("results.json")


def pct(values: list[float], p: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(p / 100 * len(ordered)) - 1))
    return round(ordered[index], 2)


async def run_task(client: httpx.AsyncClient, timings: dict[str, list[float]], holder: str) -> None:
    headers = {"X-API-Key": KEY}

    async def timed(name: str, coro):
        start = time.perf_counter()
        response = await coro
        timings.setdefault(name, []).append((time.perf_counter() - start) * 1000)
        response.raise_for_status()
        return response

    created = await timed(
        "submit",
        client.post(
            "/api/v1/tasks",
            json={"title": f"Bench task {uuid.uuid4().hex[:8]}", "purpose": "Latency workload", "lease_seconds": 30},
            headers={**headers, "Idempotency-Key": f"bench-{uuid.uuid4().hex}"},
        ),
    )
    task_id = created.json()["id"]
    lease = (await timed("acquire", client.post(f"/api/v1/tasks/{task_id}/lease", json={"holder": holder, "lease_seconds": 30}, headers=headers))).json()
    token = lease["fencing_token"]
    for _ in range(RENEWALS):
        await timed("renew", client.post(f"/api/v1/tasks/{task_id}/lease/renew", json={"holder": holder, "fencing_token": token}, headers=headers))
    await timed(
        "write",
        client.post(
            f"/api/v1/tasks/{task_id}/writes",
            json={"holder": holder, "fencing_token": token, "kind": "progress", "note": "bench step"},
            headers={**headers, "Idempotency-Key": f"bench-w-{uuid.uuid4().hex}"},
        ),
    )
    await timed(
        "complete",
        client.post(
            f"/api/v1/tasks/{task_id}/writes",
            json={"holder": holder, "fencing_token": token, "kind": "complete", "note": "done"},
            headers={**headers, "Idempotency-Key": f"bench-c-{uuid.uuid4().hex}"},
        ),
    )


async def main() -> None:
    timings: dict[str, list[float]] = {}
    queue: asyncio.Queue[int] = asyncio.Queue()
    for index in range(TASKS):
        queue.put_nowait(index)
    async with httpx.AsyncClient(base_url=API, timeout=30) as client:

        async def worker(worker_id: int) -> None:
            while not queue.empty():
                await queue.get()
                await run_task(client, timings, f"bench-w{worker_id}")

        started = time.perf_counter()
        await asyncio.gather(*(worker(i) for i in range(WORKERS)))
        elapsed = time.perf_counter() - started

    operations = sum(len(values) for values in timings.values())
    summary = {
        name: {
            "count": len(values),
            "p50_ms": pct(values, 50),
            "p95_ms": pct(values, 95),
            "p99_ms": pct(values, 99),
            "mean_ms": round(statistics.fmean(values), 2),
        }
        for name, values in sorted(timings.items())
    }
    result = {
        "workload": {"tasks": TASKS, "workers": WORKERS, "renewals_per_task": RENEWALS, "lease_seconds": 30},
        "environment": "native uvicorn (1 worker) on macOS, PostgreSQL 18 local TCP; no Docker; not a production benchmark",
        "wall_seconds": round(elapsed, 2),
        "operations": operations,
        "throughput_ops_per_second": round(operations / elapsed, 2),
        "latency": summary,
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
