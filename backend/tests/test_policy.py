"""Policy tests: deny by default, least privilege per role, and submission checks."""

import pytest

from app.contracts import Principal, TaskCreate
from app.errors import ERROR_TAXONOMY, LEASE_ERROR_CODES, DomainError
from app.policy import ACTION_ROLES, authorize, check_submission

OPERATOR = Principal(tenant_id="lab-one", caller_id="engineer-one", role="operator")
VIEWER = Principal(tenant_id="lab-one", caller_id="auditor-one", role="viewer")


@pytest.mark.parametrize(
    "action", ["submit", "acquire", "renew", "release", "write", "reclaim", "cancel", "scenario"]
)
def test_operator_can_mutate(action):
    authorize(OPERATOR, action)


@pytest.mark.parametrize(
    "action", ["submit", "acquire", "renew", "release", "write", "reclaim", "cancel", "scenario"]
)
def test_viewer_cannot_mutate(action):
    with pytest.raises(DomainError) as caught:
        authorize(VIEWER, action)
    assert caught.value.status == 403 and caught.value.code == "FORBIDDEN_ROLE"


def test_viewer_can_read():
    authorize(VIEWER, "read")


def test_unknown_action_is_denied_by_default():
    with pytest.raises(DomainError):
        authorize(OPERATOR, "delete_everything")


def test_only_known_roles_appear_in_policy():
    roles = set().union(*ACTION_ROLES.values())
    assert roles == {"operator", "viewer"}


def test_whitespace_only_title_is_rejected():
    with pytest.raises(DomainError) as caught:
        check_submission(TaskCreate(title="      ", purpose="Audit"))
    assert caught.value.status == 422


def test_every_lease_code_maps_to_a_taxonomy_category():
    for code, category in LEASE_ERROR_CODES.items():
        assert category in ERROR_TAXONOMY, code
