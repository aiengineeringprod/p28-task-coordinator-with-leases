"""Error taxonomy and the domain error type.

Messages are fixed strings. Payload content, other tenants' identifiers and driver text are
never echoed back to the caller.
"""

from typing import Final

# category -> (retryable, http status, meaning)
ERROR_TAXONOMY: Final[dict[str, tuple[bool, int, str]]] = {
    "validation": (False, 422, "The request failed a schema or policy check."),
    "authentication": (False, 401, "The X-API-Key is missing or unknown."),
    "authorization": (False, 403, "The credential's role does not allow this action."),
    "not_found": (False, 404, "The task does not exist for this tenant."),
    "conflict": (False, 409, "The lease, fencing token or idempotency key conflicts with state."),
    "unknown_remote_outcome": (
        True,
        409,
        "The write may have been applied before the response was lost. Replay with the same key.",
    ),
    "internal": (False, 500, "An unexpected local failure. See logs by request_id."),
}

# Stable lease and fencing decision codes -> taxonomy category.
LEASE_ERROR_CODES: Final[dict[str, str]] = {
    "TASK_NOT_FOUND": "not_found",
    "LEASE_HELD": "conflict",
    "LEASE_EXPIRED": "conflict",
    "LEASE_NOT_EXPIRED": "conflict",
    "NO_ACTIVE_LEASE": "conflict",
    "HOLDER_MISMATCH": "conflict",
    "FENCING_TOKEN_STALE": "conflict",
    "FENCING_TOKEN_UNKNOWN": "conflict",
    "RENEW_BUDGET_EXHAUSTED": "conflict",
    "RECLAIM_LIMIT_REACHED": "conflict",
    "TASK_FINISHED": "conflict",
    "IDEMPOTENCY_CONFLICT": "conflict",
    "UNKNOWN_OUTCOME": "unknown_remote_outcome",
}


class DomainError(Exception):
    """An error with a stable code and a fixed, caller-safe message."""

    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message
        super().__init__(code)
