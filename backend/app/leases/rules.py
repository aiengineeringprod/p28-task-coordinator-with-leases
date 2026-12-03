"""Pure lease and fencing decisions. No I/O, so every rule is unit-tested without a database.

The coordinator calls these functions while holding a row lock on the task, with the database
clock as `now`. The rules decide; the SQL in acquire/renew/release/reclaim/fenced_write applies.

Fencing model: every acquire increments the task's fence counter and the new value is the
holder's fencing token. Only the most recently issued token may write, renew or release.
A holder that paused (GC, network partition) keeps an older token and is rejected, even if it
believes its lease is still valid.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Final

FINISHED_STATUSES: Final[frozenset[str]] = frozenset({"completed", "failed", "cancelled"})


@dataclass(frozen=True)
class Decision:
    allowed: bool
    code: str | None = None

    @classmethod
    def ok(cls) -> "Decision":
        return cls(True, None)

    @classmethod
    def deny(cls, code: str) -> "Decision":
        return cls(False, code)


@dataclass(frozen=True)
class TaskState:
    status: str
    fence_counter: int
    holder: str | None
    expires_at: datetime | None
    renew_count: int
    max_renewals: int
    reclaim_count: int
    max_reclaims: int


def is_finished(status: str) -> bool:
    return status in FINISHED_STATUSES


def is_expired(expires_at: datetime | None, now: datetime) -> bool:
    """A lease is expired at or after its deadline. A missing deadline counts as expired."""
    return expires_at is None or expires_at <= now


def check_fence(state: TaskState, token: int) -> Decision:
    """Only the latest issued token is current. Older tokens are stale; future tokens are forged."""
    if token > state.fence_counter:
        return Decision.deny("FENCING_TOKEN_UNKNOWN")
    if token < state.fence_counter:
        return Decision.deny("FENCING_TOKEN_STALE")
    return Decision.ok()


def decide_acquire(state: TaskState, now: datetime) -> Decision:
    """A task can be granted when pending, or when its leased holder's lease has expired.

    An expired lease is reclaimed first by the caller, inside the same transaction.
    """
    if is_finished(state.status):
        return Decision.deny("TASK_FINISHED")
    if state.status == "leased" and not is_expired(state.expires_at, now):
        return Decision.deny("LEASE_HELD")
    return Decision.ok()


def reclaim_exceeds_limit(state: TaskState) -> bool:
    """Reclaim counts as a retry. Once it exceeds max_reclaims the task fails instead of looping."""
    return state.reclaim_count + 1 > state.max_reclaims


def decide_reclaim(state: TaskState, now: datetime) -> Decision:
    """Only an expired, active lease can be reclaimed. A live lease is never taken away."""
    if is_finished(state.status):
        return Decision.deny("TASK_FINISHED")
    if state.status != "leased":
        return Decision.deny("NO_ACTIVE_LEASE")
    if not is_expired(state.expires_at, now):
        return Decision.deny("LEASE_NOT_EXPIRED")
    return Decision.ok()


def decide_holder_action(state: TaskState, now: datetime, holder: str, token: int) -> Decision:
    """Shared gate for renew, release and writes. Checks run from the most global to the most local."""
    if is_finished(state.status):
        return Decision.deny("TASK_FINISHED")
    fence = check_fence(state, token)
    if not fence.allowed:
        return fence
    if state.status != "leased":
        return Decision.deny("NO_ACTIVE_LEASE")
    if is_expired(state.expires_at, now):
        return Decision.deny("LEASE_EXPIRED")
    if state.holder != holder:
        return Decision.deny("HOLDER_MISMATCH")
    return Decision.ok()


def decide_renew(state: TaskState, now: datetime, holder: str, token: int) -> Decision:
    gate = decide_holder_action(state, now, holder, token)
    if not gate.allowed:
        return gate
    if state.renew_count >= state.max_renewals:
        return Decision.deny("RENEW_BUDGET_EXHAUSTED")
    return Decision.ok()


def decide_write(state: TaskState, now: datetime, holder: str, token: int) -> Decision:
    return decide_holder_action(state, now, holder, token)


def decide_cancel(state: TaskState) -> Decision:
    if is_finished(state.status):
        return Decision.deny("TASK_FINISHED")
    return Decision.ok()
