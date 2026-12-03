import type { LeaseEvent, Task, TaskStatus, WriteRecord } from "./types";

export type Tone = "ok" | "warn" | "bad" | "info" | "muted";

/** Human labels for the stable codes the API returns. Unknown codes fall back to the server message. */
export const CODE_LABELS: Record<string, string> = {
  FENCING_TOKEN_STALE: "Stale fencing token",
  FENCING_TOKEN_UNKNOWN: "Forged or unissued token",
  LEASE_HELD: "Lease held by another worker",
  LEASE_EXPIRED: "Lease expired",
  LEASE_NOT_EXPIRED: "Lease still live",
  NO_ACTIVE_LEASE: "No active lease",
  HOLDER_MISMATCH: "Wrong holder",
  RENEW_BUDGET_EXHAUSTED: "Renewal budget spent",
  RECLAIM_LIMIT_REACHED: "Reclaim limit reached",
  TASK_FINISHED: "Task already finished",
  IDEMPOTENCY_CONFLICT: "Idempotency key reused",
  UNKNOWN_OUTCOME: "Unknown outcome (replay the key)",
  TASK_NOT_FOUND: "Task not found",
};

export function statusTone(status: TaskStatus): Tone {
  switch (status) {
    case "leased": return "info";
    case "pending": return "muted";
    case "completed": return "ok";
    case "failed": return "bad";
    case "cancelled": return "warn";
  }
}

/** Remaining lease time in ms, corrected to the server clock so the countdown does not trust the browser clock. */
export function remainingMs(expiresAt: string, serverTime: string, fetchedAtMs: number, nowMs: number): number {
  const serverNowAtRender = Date.parse(serverTime) + (nowMs - fetchedAtMs);
  const value = Date.parse(expiresAt) - serverNowAtRender;
  return Number.isFinite(value) ? Math.max(0, value) : 0;
}

/** Fraction of the lease window still remaining, clamped to 0..1. */
export function leaseFraction(remaining: number, leaseSeconds: number): number {
  if (leaseSeconds <= 0) return 0;
  return Math.min(1, Math.max(0, remaining / (leaseSeconds * 1000)));
}

export function riskTone(fraction: number): Tone {
  if (fraction > 0.5) return "ok";
  if (fraction > 0.2) return "warn";
  return "bad";
}

export function formatCountdown(ms: number): string {
  if (ms <= 0) return "expired";
  return `${(ms / 1000).toFixed(1)}s`;
}

/** Whether a holder may act on a task right now, from the snapshot the browser holds. */
export function canAcquire(task: Pick<Task, "status">, remaining: number): boolean {
  if (task.status === "pending") return true;
  return task.status === "leased" && remaining <= 0;
}

export function canHolderAct(task: Pick<Task, "status">, remaining: number): boolean {
  return task.status === "leased" && remaining > 0;
}

export function isFinished(status: TaskStatus): boolean {
  return status === "completed" || status === "failed" || status === "cancelled";
}

export function labelFor(code: string | null | undefined, fallback = "Request failed"): string {
  if (!code) return fallback;
  return CODE_LABELS[code] ?? fallback;
}

export interface Segment {
  holder: string;
  token: number;
  startId: number;
  endId: number | null;
  endedBy: string | null;
}

/** Lease segments for the animated timeline: one bar per grant, closed by the operation that ended it. */
export function segmentsFrom(events: LeaseEvent[]): Segment[] {
  const segments: Segment[] = [];
  let open: Segment | null = null;
  for (const event of events) {
    if (event.outcome === "rejected") continue;
    if (event.operation === "acquire" && event.outcome === "granted" && event.holder && event.fencing_token !== null) {
      if (open) {
        open.endId = event.id;
        open.endedBy = "superseded";
      }
      open = { holder: event.holder, token: event.fencing_token, startId: event.id, endId: null, endedBy: null };
      segments.push(open);
    } else if (open && ["release", "reclaim", "complete", "cancel"].includes(event.operation)) {
      open.endId = event.id;
      open.endedBy = event.operation;
      open = null;
    }
  }
  return segments;
}

export function rejectedWrites(writes: WriteRecord[]): WriteRecord[] {
  return writes.filter((write) => write.outcome === "rejected");
}

export interface TaskForm {
  title: string;
  purpose: string;
  lease_seconds: number;
  max_renewals: number;
  max_reclaims: number;
}

export const defaultTaskForm: TaskForm = {
  title: "Reconcile invoice batch 7",
  purpose: "Month-end reconciliation",
  lease_seconds: 4,
  max_renewals: 10,
  max_reclaims: 2,
};

const HOLDER_PATTERN = /^[a-z0-9][a-z0-9._-]{0,63}$/;

function inRange(value: number, low: number, high: number, name: string): number {
  if (!Number.isInteger(value) || value < low || value > high) {
    throw new RangeError(`${name} must be between ${low} and ${high}`);
  }
  return value;
}

/** Builds the submission body. Bounds mirror the API; the server still validates everything. */
export function buildTaskBody(form: TaskForm) {
  const title = form.title.trim();
  if (title.length < 3 || title.length > 120) throw new RangeError("title must be 3 to 120 characters");
  return {
    title,
    purpose: form.purpose.trim().slice(0, 240) || "Coordinator demo",
    lease_seconds: inRange(form.lease_seconds, 1, 120, "lease_seconds"),
    max_renewals: inRange(form.max_renewals, 1, 50, "max_renewals"),
    max_reclaims: inRange(form.max_reclaims, 0, 5, "max_reclaims"),
  };
}

export function validHolder(holder: string): boolean {
  return HOLDER_PATTERN.test(holder);
}

export function buildAcquireBody(holder: string, leaseSeconds?: number) {
  if (!validHolder(holder)) throw new RangeError("holder must be lowercase letters, digits, dots, dashes or underscores");
  return leaseSeconds === undefined ? { holder } : { holder, lease_seconds: inRange(leaseSeconds, 1, 120, "lease_seconds") };
}

/** Quiz scoring. An unanswered question earns nothing. */
export function scoreAnswers(correct: number[], answers: Record<number, number>): number {
  return correct.filter((value, index) => answers[index] === value).length;
}
