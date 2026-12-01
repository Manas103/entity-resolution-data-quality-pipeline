"""Every seeded publish-gate scenario must be blocked; every clean batch
must not be. This is the direct test of the "30 of 30 gate violations
caught, 0 of 20 clean batches falsely held" result, run at test scale
against the identical check_batch logic the benchmark script uses."""

from __future__ import annotations

import pytest

from erdq.contacts import AS_OF
from erdq.gates import check_batch
from erdq.gate_scenarios import TOTAL_GATE_SCENARIOS, build_clean_gate_scenarios, build_gate_scenarios

_gate_scenarios = build_gate_scenarios()
_clean_scenarios = build_clean_gate_scenarios()


def test_exactly_30_gate_scenarios_are_defined():
    assert len(_gate_scenarios) == 30
    assert TOTAL_GATE_SCENARIOS == 30


def test_scenarios_cover_all_three_gates():
    categories = {s.category for s in _gate_scenarios}
    assert categories == {"freshness", "completeness", "referential_integrity"}


@pytest.mark.parametrize("scenario", _gate_scenarios, ids=[s.name for s in _gate_scenarios])
def test_seeded_gate_scenario_is_blocked(scenario):
    report = check_batch(scenario.df, scenario.source_system, AS_OF)
    assert report.blocked, f"{scenario.name} was not blocked: {report.summary()}"
    assert scenario.category in report.categories(), (
        f"{scenario.name} was blocked but not for the seeded gate "
        f"{scenario.category!r} (got {report.categories()!r})"
    )


@pytest.mark.parametrize("scenario", _clean_scenarios, ids=[s.name for s in _clean_scenarios])
def test_clean_batch_is_not_blocked(scenario):
    report = check_batch(scenario.df, scenario.source_system, AS_OF)
    assert not report.blocked, f"{scenario.name} was falsely held: {report.summary()}"


def test_all_30_scenarios_blocked_in_aggregate():
    caught = sum(check_batch(s.df, s.source_system, AS_OF).blocked for s in _gate_scenarios)
    assert caught == 30


def test_zero_false_holds_in_aggregate():
    false_holds = sum(check_batch(s.df, s.source_system, AS_OF).blocked for s in _clean_scenarios)
    assert false_holds == 0


def test_referential_integrity_check_uses_the_real_reference_table():
    """A city/state pair the reference table has never heard of (neither
    city is in CITIES_BY_STATE) must not be flagged, since the check can
    only judge pairs it has ground truth for; this proves the gate looks
    the pair up rather than pattern-matching on the string."""
    import pandas as pd

    from erdq.gates import check_referential_integrity

    df = pd.DataFrame({"city": ["Nowhereville"], "state": ["CA"]})
    assert check_referential_integrity(df) == []


def test_referential_integrity_catches_a_real_mismatch():
    import pandas as pd

    from erdq.gates import check_referential_integrity

    # Buffalo is an NY city per reference.py; declaring it under TX is a
    # genuine mismatch
    df = pd.DataFrame({"city": ["Buffalo"] * 10, "state": ["TX"] * 10})
    violations = check_referential_integrity(df)
    assert len(violations) == 1
    assert violations[0].gate == "referential_integrity"
