import { describe, expect, it } from "vitest";
import {
  buildAcquireBody, buildTaskBody, canAcquire, canHolderAct, defaultTaskForm, formatCountdown, labelFor,
  leaseFraction, remainingMs, rejectedWrites, riskTone, scoreAnswers, segmentsFrom, statusTone, validHolder,
} from "./logic";
import type { LeaseEvent, Task, WriteRecord } from "./types";

const ev = (id: number, operation: LeaseEvent["operation"], outcome: string, holder: string | null = null, token: number | null = null): LeaseEvent => ({
  id, task_id: "t", operation, holder, fencing_token: token, outcome, reason: "", correlation_id: "c", at: "2026-12-03T10:00:00Z",
});

describe("countdown and risk", () => {
  it("corrects the browser clock to the server clock", () => {
    // The server said 10:00:00.000 when we fetched at local t=1000. At local t=1500 the server is at 10:00:00.500.
    const remaining = remainingMs("2026-12-03T10:00:02.000Z", "2026-12-03T10:00:00.000Z", 1000, 1500);
    expect(remaining).toBe(1500);
  });

  it("never goes negative", () => {
    expect(remainingMs("2026-12-03T10:00:00.000Z", "2026-12-03T10:00:05.000Z", 0, 0)).toBe(0);
  });

  it("clamps the lease fraction and grades risk", () => {
    expect(leaseFraction(5000, 10)).toBe(0.5);
    expect(leaseFraction(20000, 10)).toBe(1);
    expect(leaseFraction(-5, 10)).toBe(0);
    expect(riskTone(0.9)).toBe("ok");
    expect(riskTone(0.3)).toBe("warn");
    expect(riskTone(0.1)).toBe("bad");
  });

  it("formats expired leases plainly", () => {
    expect(formatCountdown(0)).toBe("expired");
    expect(formatCountdown(2345)).toBe("2.3s");
  });
});

describe("actions allowed on a task", () => {
  const leased = { status: "leased" } as Pick<Task, "status">;
  it("allows acquire only when pending or when a leased lease has run out", () => {
    expect(canAcquire({ status: "pending" }, 0)).toBe(true);
    expect(canAcquire(leased, 0)).toBe(true);
    expect(canAcquire(leased, 1000)).toBe(false);
    expect(canAcquire({ status: "completed" }, 0)).toBe(false);
  });

  it("lets the holder act only while the lease is live", () => {
    expect(canHolderAct(leased, 1)).toBe(true);
    expect(canHolderAct(leased, 0)).toBe(false);
    expect(canHolderAct({ status: "pending" }, 1)).toBe(false);
  });

  it("maps statuses to tones", () => {
    expect(statusTone("completed")).toBe("ok");
    expect(statusTone("failed")).toBe("bad");
    expect(statusTone("leased")).toBe("info");
  });
});

describe("segments for the animated timeline", () => {
  it("opens one segment per grant and closes it on release, reclaim or completion", () => {
    const events = [
      ev(1, "acquire", "granted", "worker-a", 1),
      ev(2, "renew", "renewed", "worker-a", 1),
      ev(3, "acquire", "rejected", "worker-z"),
      ev(4, "reclaim", "reclaimed", "worker-a", 1),
      ev(5, "acquire", "granted", "worker-b", 2),
      ev(6, "complete", "accepted", "worker-b", 2),
    ];
    expect(segmentsFrom(events)).toEqual([
      { holder: "worker-a", token: 1, startId: 1, endId: 4, endedBy: "reclaim" },
      { holder: "worker-b", token: 2, startId: 5, endId: 6, endedBy: "complete" },
    ]);
  });

  it("marks a grant superseded when a new grant arrives without a close event", () => {
    const segments = segmentsFrom([ev(1, "acquire", "granted", "worker-a", 1), ev(2, "acquire", "granted", "worker-b", 2)]);
    expect(segments[0]).toMatchObject({ endId: 2, endedBy: "superseded" });
    expect(segments[1]).toMatchObject({ holder: "worker-b", endId: null });
  });

  it("filters rejected writes out of the main lane", () => {
    const writes: WriteRecord[] = [
      { id: "1", task_id: "t", holder: "worker-a", fencing_token: 1, kind: "progress", outcome: "rejected", reason: "FENCING_TOKEN_STALE", note: "", at: "" },
      { id: "2", task_id: "t", holder: "worker-b", fencing_token: 2, kind: "progress", outcome: "accepted", reason: "", note: "", at: "" },
    ];
    expect(rejectedWrites(writes).map((w) => w.id)).toEqual(["1"]);
  });
});

describe("request builders and labels", () => {
  it("validates holder identifiers the same way the API does", () => {
    expect(validHolder("worker-a.1")).toBe(true);
    expect(validHolder("../etc")).toBe(false);
    expect(validHolder("Worker A")).toBe(false);
  });

  it("builds bounded task and acquire bodies", () => {
    expect(buildTaskBody(defaultTaskForm)).toMatchObject({ lease_seconds: 4, max_reclaims: 2 });
    expect(() => buildTaskBody({ ...defaultTaskForm, lease_seconds: 0 })).toThrow(RangeError);
    expect(() => buildTaskBody({ ...defaultTaskForm, title: "ab" })).toThrow(RangeError);
    expect(buildAcquireBody("worker-a", 5)).toEqual({ holder: "worker-a", lease_seconds: 5 });
    expect(() => buildAcquireBody("BAD HOLDER")).toThrow(RangeError);
  });

  it("labels stable codes and falls back for unknown ones", () => {
    expect(labelFor("FENCING_TOKEN_STALE")).toBe("Stale fencing token");
    expect(labelFor("SOMETHING_NEW", "Fallback")).toBe("Fallback");
    expect(labelFor(null)).toBe("Request failed");
  });

  it("scores quiz answers and ignores unanswered questions", () => {
    expect(scoreAnswers([0, 1, 2], { 0: 0, 1: 1 })).toBe(2);
    expect(scoreAnswers([0, 1, 2], {})).toBe(0);
  });
});
