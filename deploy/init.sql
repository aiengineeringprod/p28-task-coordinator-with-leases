-- P28 schema. Idempotent: safe to run on every start. No semicolons inside comments or strings.
-- tasks: one row per unit of work. fence_counter is the latest fencing token issued, and only it may write.
CREATE TABLE IF NOT EXISTS tasks (
  id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  caller_id text NOT NULL,
  title text NOT NULL,
  purpose text NOT NULL,
  status text NOT NULL CHECK (status IN ('pending','leased','completed','failed','cancelled')),
  fence_counter bigint NOT NULL DEFAULT 0,
  current_lease_id uuid,
  current_holder text,
  lease_expires_at timestamptz,
  lease_seconds integer NOT NULL CHECK (lease_seconds BETWEEN 1 AND 120),
  renew_count integer NOT NULL DEFAULT 0,
  max_renewals integer NOT NULL CHECK (max_renewals BETWEEN 1 AND 50),
  reclaim_count integer NOT NULL DEFAULT 0,
  max_reclaims integer NOT NULL CHECK (max_reclaims BETWEEN 0 AND 5),
  error_code text,
  idempotency_key text NOT NULL,
  request_fingerprint text NOT NULL,
  correlation_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  CONSTRAINT tasks_idempotency_unique UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS tasks_tenant_updated_idx ON tasks (tenant_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS tasks_expiry_idx ON tasks (status, lease_expires_at);
-- leases: one row per grant. The fencing token is unique per task and never reused.
CREATE TABLE IF NOT EXISTS leases (
  id uuid PRIMARY KEY,
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  tenant_id text NOT NULL,
  holder text NOT NULL,
  fencing_token bigint NOT NULL,
  status text NOT NULL CHECK (status IN ('active','released','reclaimed','completed')),
  acquired_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  expires_at timestamptz NOT NULL,
  renewals integer NOT NULL DEFAULT 0,
  ended_at timestamptz,
  end_reason text,
  CONSTRAINT leases_token_unique UNIQUE (task_id, fencing_token)
);
CREATE INDEX IF NOT EXISTS leases_task_idx ON leases (task_id, fencing_token DESC);
-- lease_events: the ordered timeline of every lease operation, including rejections.
CREATE TABLE IF NOT EXISTS lease_events (
  id bigserial PRIMARY KEY,
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  tenant_id text NOT NULL,
  operation text NOT NULL,
  holder text,
  fencing_token bigint,
  outcome text NOT NULL,
  reason text NOT NULL DEFAULT '',
  correlation_id text NOT NULL,
  at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS lease_events_task_idx ON lease_events (task_id, id);
-- fenced_writes: holder writes with their token. Idempotent per (tenant, task, Idempotency-Key).
CREATE TABLE IF NOT EXISTS fenced_writes (
  id uuid PRIMARY KEY,
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  tenant_id text NOT NULL,
  holder text NOT NULL,
  fencing_token bigint NOT NULL,
  kind text NOT NULL CHECK (kind IN ('progress','complete')),
  outcome text NOT NULL CHECK (outcome IN ('accepted','rejected')),
  reason text NOT NULL DEFAULT '',
  note text NOT NULL DEFAULT '',
  idempotency_key text NOT NULL,
  request_fingerprint text NOT NULL,
  correlation_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT fenced_writes_idem_unique UNIQUE (tenant_id, task_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS fenced_writes_task_idx ON fenced_writes (task_id, created_at);
CREATE TABLE IF NOT EXISTS audit_events (
  id bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  actor text NOT NULL,
  action text NOT NULL,
  resource text NOT NULL,
  policy_version text NOT NULL,
  outcome text NOT NULL,
  request_id text NOT NULL,
  at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_tenant_idx ON audit_events (tenant_id, id DESC);
