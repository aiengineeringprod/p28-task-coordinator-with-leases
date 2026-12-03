// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import LeaseTimeline from "./LeaseTimeline";
import type { Timeline } from "./types";

afterEach(cleanup);

const base = {
  id: "11111111-1111-4111-8111-111111111111",
  tenant_id: "lab-one",
  title: "Reconcile invoice batch 7",
  purpose: "Month-end",
  lease_seconds: 4,
  renew_count: 0,
  max_renewals: 10,
  reclaim_count: 1,
  max_reclaims: 2,
  error_code: null,
  correlation_id: "c",
  created_at: "2026-12-03T10:00:00Z",
  updated_at: "2026-12-03T10:00:03Z",
  finished_at: null,
};

const timeline: Timeline = {
  server_time: "2026-12-03T10:00:03.000Z",
  task: { ...base, status: "leased", fencing_token: 2, holder: "worker-b", lease_expires_at: "2026-12-03T10:00:06.000Z" },
  events: [
    { id: 1, task_id: base.id, operation: "acquire", holder: "worker-a", fencing_token: 1, outcome: "granted", reason: "", correlation_id: "c", at: "2026-12-03T10:00:00.000Z" },
    { id: 2, task_id: base.id, operation: "reclaim", holder: "worker-a", fencing_token: 1, outcome: "reclaimed", reason: "LEASE_EXPIRED", correlation_id: "c", at: "2026-12-03T10:00:02.000Z" },
    { id: 3, task_id: base.id, operation: "acquire", holder: "worker-b", fencing_token: 2, outcome: "granted", reason: "", correlation_id: "c", at: "2026-12-03T10:00:02.500Z" },
  ],
  writes: [
    { id: "w1", task_id: base.id, holder: "worker-a", fencing_token: 1, kind: "progress", outcome: "rejected", reason: "FENCING_TOKEN_STALE", note: "late write", at: "2026-12-03T10:00:02.900Z" },
  ],
};

test("shows the fencing token, the holder and a countdown corrected to server time", () => {
  // Fetched at the same instant the server reported, so 3 seconds remain of a 4-second window.
  render(<LeaseTimeline timeline={timeline} fetchedAt={1000} now={1000} />);
  expect(screen.getByTestId("fencing-token").textContent).toContain("token 2");
  expect(screen.getByTestId("countdown").textContent).toContain("3.0s");
  expect(screen.getByTestId("countdown").textContent).toContain("holder worker-b");
});

test("renders one lane segment per grant, with the closing operation", () => {
  render(<LeaseTimeline timeline={timeline} fetchedAt={1000} now={1000} />);
  const lane = screen.getByRole("list", { name: "Lease segments, one per grant" });
  const segments = within(lane).getAllByRole("listitem");
  expect(segments).toHaveLength(2);
  expect(segments[0].getAttribute("aria-label")).toBe("worker-a held token 1, reclaim");
  expect(segments[1].getAttribute("aria-label")).toBe("worker-b held token 2, still live");
});

test("lists rejected stale writes with their stable label and token", () => {
  render(<LeaseTimeline timeline={timeline} fetchedAt={1000} now={1000} />);
  const rejected = screen.getByRole("list", { name: "Rejected writes" });
  expect(within(rejected).getByText("Stale fencing token")).toBeTruthy();
  expect(rejected.textContent).toContain("sent token 1");
});

test("shows an expired countdown once the deadline has passed", () => {
  render(<LeaseTimeline timeline={timeline} fetchedAt={1000} now={9000} />);
  expect(screen.getByTestId("countdown").textContent).toContain("expired");
});
