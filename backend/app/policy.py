"""Deterministic policy: deny by default, least privilege, no model in the loop.

The policy gate runs at the final enforcement point (the coordinator operation), not only at
the route. Nothing in a request body can widen a role or a tenant.
"""

import hashlib
import json
from typing import Final

from .contracts import Principal, TaskCreate
from .errors import DomainError

POLICY_VERSION: Final[str] = "p28-policy-2026-12-01"
ACTION_ROLES: Final[dict[str, frozenset[str]]] = {
    "read": frozenset({"operator", "viewer"}),
    "submit": frozenset({"operator"}),
    "acquire": frozenset({"operator"}),
    "renew": frozenset({"operator"}),
    "release": frozenset({"operator"}),
    "write": frozenset({"operator"}),
    "reclaim": frozenset({"operator"}),
    "cancel": frozenset({"operator"}),
    "scenario": frozenset({"operator"}),
}


def authorize(principal: Principal, action: str) -> None:
    if principal.role not in ACTION_ROLES.get(action, frozenset()):
        raise DomainError(403, "FORBIDDEN_ROLE", "This credential cannot perform that action")


def check_submission(body: TaskCreate) -> None:
    """Reject titles that are only whitespace; the schema already bounds length and type."""
    if not body.title.strip() or not body.purpose.strip():
        raise DomainError(422, "VALIDATION_FAILED", "Invalid fields: title, purpose")


def request_fingerprint(principal: Principal, body: TaskCreate) -> str:
    """Stable hash of the caller-visible request. An idempotent replay must match it exactly."""
    canonical = json.dumps(
        {"tenant": principal.tenant_id, "caller": principal.caller_id, **body.model_dump()},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def write_fingerprint(task_id: str, holder: str, token: int, kind: str, note: str) -> str:
    canonical = json.dumps(
        {"task": task_id, "holder": holder, "token": token, "kind": kind, "note": note},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def clamp_lease_seconds(requested: int | None, default: int, low: int, high: int) -> int:
    value = default if requested is None else requested
    return max(low, min(high, value))
