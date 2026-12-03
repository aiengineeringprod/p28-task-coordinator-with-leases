"""Knowledge allowlist and scenario fixture integrity. No database."""

import pytest

from app.errors import DomainError
from app.knowledge import SOURCE_MODULES, read_source
from app.scenarios import ALLOWED_OPS, load_scenarios, scenario_by_name


def test_allowlisted_module_is_readable_and_contains_its_code():
    path, text = read_source("rules")
    assert path == "leases/rules.py"
    assert "def check_fence" in text


@pytest.mark.parametrize("module", ["../config", "config", "auth", "", "secrets"])
def test_unlisted_module_is_refused(module):
    with pytest.raises(DomainError) as caught:
        read_source(module)
    assert caught.value.status == 404


def test_allowlist_never_exposes_configuration_or_keys():
    for relative in SOURCE_MODULES.values():
        assert "config" not in relative and "auth" not in relative


def test_scenarios_fixture_loads_with_known_vocabulary():
    data = load_scenarios()
    assert len(data["scenarios"]) >= 6
    for scenario in data["scenarios"]:
        assert scenario["expected_codes"], scenario["name"]
        for step in scenario["steps"]:
            assert step["op"] in ALLOWED_OPS, (scenario["name"], step["op"])


def test_scenario_lookup_by_name():
    assert scenario_by_name("stale-holder-after-pause")["expected_codes"] == ["FENCING_TOKEN_STALE"]
    with pytest.raises(DomainError) as caught:
        scenario_by_name("no-such-scenario")
    assert caught.value.status == 404
