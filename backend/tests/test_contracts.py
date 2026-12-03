"""Contract tests: strict schemas, bounds, and the request fingerprint."""

import pytest
from pydantic import ValidationError

from app.contracts import LeaseAcquire, LeaseRenew, Principal, TaskCreate, WriteCreate
from app.policy import clamp_lease_seconds, request_fingerprint, write_fingerprint


def test_task_create_defaults_and_strictness():
    body = TaskCreate(title="Reconcile batch", purpose="Audit")
    assert (body.lease_seconds, body.max_renewals, body.max_reclaims) == (10, 10, 2)
    with pytest.raises(ValidationError):
        TaskCreate(title="Reconcile batch", purpose="Audit", tenant_id="someone-else")


@pytest.mark.parametrize("title", ["ab", "x" * 121])
def test_task_title_bounds(title):
    with pytest.raises(ValidationError):
        TaskCreate(title=title, purpose="Audit")


@pytest.mark.parametrize("seconds", [0, 121])
def test_lease_seconds_bounds(seconds):
    with pytest.raises(ValidationError):
        TaskCreate(title="Reconcile batch", purpose="Audit", lease_seconds=seconds)


@pytest.mark.parametrize("holder", ["Worker-A", "../etc", "a b", "", "-lead"])
def test_holder_pattern_rejects_unsafe_identifiers(holder):
    with pytest.raises(ValidationError):
        LeaseAcquire(holder=holder)


def test_holder_pattern_accepts_lowercase_identifier():
    assert LeaseAcquire(holder="worker-a.1").holder == "worker-a.1"


def test_fencing_token_must_be_positive():
    with pytest.raises(ValidationError):
        LeaseRenew(holder="worker-a", fencing_token=0)


def test_write_kind_is_a_closed_set():
    with pytest.raises(ValidationError):
        WriteCreate(holder="worker-a", fencing_token=1, kind="delete")


def test_principal_role_is_closed():
    with pytest.raises(ValidationError):
        Principal(tenant_id="lab-one", caller_id="engineer-one", role="admin")


@pytest.mark.parametrize(("requested", "expected"), [(None, 10), (0, 1), (500, 120), (30, 30)])
def test_lease_seconds_are_clamped(requested, expected):
    assert clamp_lease_seconds(requested, 10, 1, 120) == expected


def test_request_fingerprint_is_stable_and_tenant_scoped():
    from app.contracts import Principal as P

    body = TaskCreate(title="Reconcile batch", purpose="Audit")
    a = request_fingerprint(P(tenant_id="lab-one", caller_id="engineer-one", role="operator"), body)
    b = request_fingerprint(P(tenant_id="lab-one", caller_id="engineer-one", role="operator"), body)
    c = request_fingerprint(P(tenant_id="lab-two", caller_id="engineer-one", role="operator"), body)
    assert a == b and a != c


def test_write_fingerprint_changes_with_token_or_kind():
    base = write_fingerprint("t1", "worker-a", 1, "progress", "note")
    assert base == write_fingerprint("t1", "worker-a", 1, "progress", "note")
    assert base != write_fingerprint("t1", "worker-a", 2, "progress", "note")
    assert base != write_fingerprint("t1", "worker-a", 1, "complete", "note")
