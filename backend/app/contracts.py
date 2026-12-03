"""Versioned request and response contracts. Strict models: unknown fields are rejected.

Tenant and caller identity are never read from a request body. They come from the API key.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

CONTRACT_VERSION = "p28.v1"

Holder = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=240)]
Role = Literal["operator", "viewer"]
TaskStatus = Literal["pending", "leased", "completed", "failed", "cancelled"]
WriteKind = Literal["progress", "complete"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Principal(Strict):
    tenant_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{3,40}$")]
    caller_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9._-]{3,64}$")]
    role: Role


class TaskCreate(Strict):
    title: Annotated[str, StringConstraints(min_length=3, max_length=120)] = Field(
        description="Short human label for the unit of work.",
        examples=["Reconcile invoice batch 7"],
    )
    purpose: ShortText = Field(
        description="Why the work exists. Stored for audit, never used for routing.",
        examples=["Month-end reconciliation"],
    )
    lease_seconds: int = Field(
        default=10, ge=1, le=120, description="Default lease window (the deadline for each holder)."
    )
    max_renewals: int = Field(default=10, ge=1, le=50, description="Renewal budget per lease.")
    max_reclaims: int = Field(
        default=2, ge=0, le=5, description="Retry limit: expired leases reclaimed before failure."
    )


class TaskView(BaseModel):
    id: UUID
    tenant_id: str
    title: str
    purpose: str
    status: TaskStatus
    fencing_token: int = Field(
        description="Latest fencing token issued. Only this token may write."
    )
    holder: str | None
    lease_expires_at: datetime | None
    lease_seconds: int
    renew_count: int
    max_renewals: int
    reclaim_count: int
    max_reclaims: int
    error_code: str | None
    correlation_id: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class LeaseAcquire(Strict):
    holder: Holder = Field(examples=["worker-a"])
    lease_seconds: int | None = Field(
        default=None, ge=1, le=120, description="Overrides the task default for this lease."
    )


class LeaseRenew(Strict):
    holder: Holder = Field(examples=["worker-a"])
    fencing_token: int = Field(
        ge=1, description="The token from acquire. Older tokens are stale.", examples=[1]
    )
    lease_seconds: int | None = Field(
        default=None,
        ge=1,
        le=120,
        description="New window from now. Defaults to the task's lease_seconds.",
    )

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"holder": "worker-a", "fencing_token": 1, "lease_seconds": 10}]
        },
    )


class LeaseRelease(Strict):
    holder: Holder
    fencing_token: int = Field(ge=1)


class LeaseView(BaseModel):
    lease_id: UUID
    task_id: UUID
    holder: str
    fencing_token: int
    status: Literal["active", "released", "reclaimed", "completed"]
    acquired_at: datetime
    expires_at: datetime
    renewals: int


class WriteCreate(Strict):
    holder: Holder
    fencing_token: int = Field(ge=1, description="The token the holder received from acquire.")
    kind: WriteKind = "progress"
    note: str = Field(default="", max_length=240)
    drop_response: bool = Field(
        default=False,
        description="Fault injection for demos: the write is applied but the response is lost (409 UNKNOWN_OUTCOME).",
    )


class WriteView(BaseModel):
    id: UUID
    task_id: UUID
    holder: str
    fencing_token: int
    kind: WriteKind
    outcome: Literal["accepted", "rejected"]
    reason: str
    note: str
    at: datetime


class LeaseEventView(BaseModel):
    id: int
    task_id: UUID
    operation: Literal["acquire", "renew", "release", "reclaim", "write", "complete", "cancel"]
    holder: str | None
    fencing_token: int | None
    outcome: str
    reason: str
    correlation_id: str
    at: datetime


class TimelineView(BaseModel):
    server_time: datetime
    task: TaskView
    events: list[LeaseEventView]
    writes: list[WriteView]


class SweepResult(BaseModel):
    reclaimed: int
    task_ids: list[UUID]


class SnapshotView(BaseModel):
    server_time: datetime
    counts_by_status: dict[str, int]
    active_leases: int
    rejected_writes_recent: int
    tasks: list[TaskView]


class OperationMetrics(BaseModel):
    window_seconds: int
    operations: dict[str, dict[str, int]]
    rejected_writes_total: int
    lease_handoffs: int


class TaxonomyEntry(BaseModel):
    category: str
    retryable: bool
    http_status: int
    meaning: str


class ScenarioSummary(BaseModel):
    name: str
    description: str
    steps: int
    expected_codes: list[str]


class ScenarioStepResult(BaseModel):
    index: int
    op: str
    holder: str | None
    outcome: str
    code: str | None
    fencing_token: int | None


class ScenarioRun(BaseModel):
    scenario: str
    task_id: UUID
    steps: list[ScenarioStepResult]
    timeline: TimelineView


class AuditView(BaseModel):
    id: int
    actor: str
    action: str
    resource: str
    policy_version: str
    outcome: str
    request_id: str
    at: datetime


class SourceView(BaseModel):
    module: str
    path: str
    source: str


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody
    request_id: str
