"""Unit tests for the pure lease and fencing rules. No database."""

from datetime import UTC, datetime, timedelta

import pytest

from app.leases.rules import (
    TaskState,
    check_fence,
    decide_acquire,
    decide_cancel,
    decide_holder_action,
    decide_reclaim,
    decide_renew,
    decide_write,
    is_expired,
    reclaim_exceeds_limit,
)

NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
LIVE = NOW + timedelta(seconds=5)
DEAD = NOW - timedelta(seconds=1)


def state(**overrides) -> TaskState:
    base = dict(
        status="leased",
        fence_counter=2,
        holder="worker-b",
        expires_at=LIVE,
        renew_count=0,
        max_renewals=3,
        reclaim_count=0,
        max_reclaims=2,
    )
    base.update(overrides)
    return TaskState(**base)


def test_expiry_is_inclusive_at_the_deadline():
    assert is_expired(NOW, NOW) is True
    assert is_expired(NOW + timedelta(microseconds=1), NOW) is False


def test_missing_deadline_counts_as_expired():
    assert is_expired(None, NOW) is True


def test_current_token_is_accepted():
    assert check_fence(state(), 2).allowed is True


def test_older_token_is_stale():
    decision = check_fence(state(), 1)
    assert not decision.allowed and decision.code == "FENCING_TOKEN_STALE"


def test_future_token_was_never_issued():
    decision = check_fence(state(), 3)
    assert not decision.allowed and decision.code == "FENCING_TOKEN_UNKNOWN"


def test_acquire_grants_pending_task():
    assert decide_acquire(state(status="pending", expires_at=None, holder=None), NOW).allowed


def test_acquire_refused_while_lease_is_live():
    decision = decide_acquire(state(), NOW)
    assert not decision.allowed and decision.code == "LEASE_HELD"


def test_acquire_allowed_on_expired_lease_after_reclaim():
    assert decide_acquire(state(expires_at=DEAD), NOW).allowed


def test_finished_task_cannot_be_acquired():
    decision = decide_acquire(state(status="completed"), NOW)
    assert decision.code == "TASK_FINISHED"


def test_renew_extends_for_latest_holder_within_budget():
    assert decide_renew(state(), NOW, "worker-b", 2).allowed


def test_renew_refused_after_expiry():
    decision = decide_renew(state(expires_at=DEAD), NOW, "worker-b", 2)
    assert decision.code == "LEASE_EXPIRED"


def test_renew_refused_for_wrong_holder_with_current_token():
    assert decide_renew(state(), NOW, "worker-a", 2).code == "HOLDER_MISMATCH"


def test_renew_budget_is_enforced():
    assert decide_renew(state(renew_count=3), NOW, "worker-b", 2).code == "RENEW_BUDGET_EXHAUSTED"


def test_reclaim_refused_for_live_lease():
    assert decide_reclaim(state(), NOW).code == "LEASE_NOT_EXPIRED"


def test_reclaim_allowed_only_for_expired_active_lease():
    assert decide_reclaim(state(expires_at=DEAD), NOW).allowed
    assert decide_reclaim(state(status="pending", expires_at=None), NOW).code == "NO_ACTIVE_LEASE"


@pytest.mark.parametrize(("reclaims", "exceeded"), [(0, False), (1, False), (2, True)])
def test_reclaim_limit_boundary(reclaims, exceeded):
    # max_reclaims=2: the second reclaim is allowed, the third would exceed the budget.
    assert reclaim_exceeds_limit(state(reclaim_count=reclaims, max_reclaims=2)) is exceeded


def test_write_gate_rejects_stale_token_before_checking_expiry():
    decision = decide_write(state(expires_at=DEAD), NOW, "worker-a", 1)
    assert decision.code == "FENCING_TOKEN_STALE"


def test_write_gate_reports_lease_expired_for_current_token():
    assert decide_holder_action(state(expires_at=DEAD), NOW, "worker-b", 2).code == "LEASE_EXPIRED"


def test_write_after_reclaim_has_no_active_lease():
    assert (
        decide_write(state(status="pending", expires_at=None), NOW, "worker-b", 2).code
        == "NO_ACTIVE_LEASE"
    )


def test_cancel_refused_for_finished_task():
    assert decide_cancel(state(status="cancelled")).code == "TASK_FINISHED"
    assert decide_cancel(state(status="leased")).allowed
