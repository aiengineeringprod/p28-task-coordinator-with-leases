export type Role = "operator" | "viewer";

export interface Session {
  tenant_id: string;
  caller_id: string;
  role: Role;
}

export type TaskStatus = "pending" | "leased" | "completed" | "failed" | "cancelled";

export interface Task {
  id: string;
  tenant_id: string;
  title: string;
  purpose: string;
  status: TaskStatus;
  fencing_token: number;
  holder: string | null;
  lease_expires_at: string | null;
  lease_seconds: number;
  renew_count: number;
  max_renewals: number;
  reclaim_count: number;
  max_reclaims: number;
  error_code: string | null;
  correlation_id: string;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
}

export interface Lease {
  lease_id: string;
  task_id: string;
  holder: string;
  fencing_token: number;
  status: "active" | "released" | "reclaimed" | "completed";
  acquired_at: string;
  expires_at: string;
  renewals: number;
}

export type LeaseOperation = "acquire" | "renew" | "release" | "reclaim" | "write" | "complete" | "cancel";

export interface LeaseEvent {
  id: number;
  task_id: string;
  operation: LeaseOperation;
  holder: string | null;
  fencing_token: number | null;
  outcome: string;
  reason: string;
  correlation_id: string;
  at: string;
}

export interface WriteRecord {
  id: string;
  task_id: string;
  holder: string;
  fencing_token: number;
  kind: "progress" | "complete";
  outcome: "accepted" | "rejected";
  reason: string;
  note: string;
  at: string;
}

export interface Timeline {
  server_time: string;
  task: Task;
  events: LeaseEvent[];
  writes: WriteRecord[];
}

export interface Snapshot {
  server_time: string;
  counts_by_status: Record<string, number>;
  active_leases: number;
  rejected_writes_recent: number;
  tasks: Task[];
}

export interface OperationMetrics {
  window_seconds: number;
  operations: Record<string, Record<string, number>>;
  rejected_writes_total: number;
  lease_handoffs: number;
}

export interface AuditRow {
  id: number;
  actor: string;
  action: string;
  resource: string;
  policy_version: string;
  outcome: string;
  request_id: string;
  at: string;
}

export interface SourceView {
  module: string;
  path: string;
  source: string;
}

export interface ScenarioSummary {
  name: string;
  description: string;
  steps: number;
  expected_codes: string[];
}

export interface ScenarioRun {
  scenario: string;
  task_id: string;
  steps: { index: number; op: string; holder: string | null; outcome: string; code: string | null; fencing_token: number | null }[];
  timeline: Timeline;
}
