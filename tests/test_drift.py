"""Every seeded schema-drift scenario must be caught; every clean batch
must not be. This is the direct test of the "31 of 31 quarantined, 0
clean batches falsely held" result, run at test scale rather than the full
benchmark scale (the scenarios are already small, 400 rows each, so the
benchmark script and this test run the identical check_batch logic over
the identical scenario builders)."""

from __future__ import annotations

import pytest

from erdq.drift import check_batch
from erdq.drift_scenarios import TOTAL_DRIFT_SCENARIOS, build_clean_scenarios, build_drift_scenarios

_drift_scenarios = build_drift_scenarios()
_clean_scenarios = build_clean_scenarios()


def test_exactly_31_drift_scenarios_are_defined():
    assert len(_drift_scenarios) == 31
    assert TOTAL_DRIFT_SCENARIOS == 31


def test_scenarios_cover_all_three_categories():
    categories = {s.category for s in _drift_scenarios}
    assert categories == {"renamed_column", "changed_type", "unit_swap"}


@pytest.mark.parametrize("scenario", _drift_scenarios, ids=[s.name for s in _drift_scenarios])
def test_seeded_drift_scenario_is_quarantined(scenario):
    report = check_batch(scenario.df, scenario.source_system)
    assert report.quarantined, f"{scenario.name} was not quarantined: {report.summary()}"
    assert scenario.category in report.categories(), (
        f"{scenario.name} was quarantined but not for the seeded category "
        f"{scenario.category!r} (got {report.categories()!r})"
    )


@pytest.mark.parametrize("scenario", _clean_scenarios, ids=[s.name for s in _clean_scenarios])
def test_clean_batch_is_not_quarantined(scenario):
    report = check_batch(scenario.df, scenario.source_system)
    assert not report.quarantined, f"{scenario.name} was falsely held: {report.summary()}"


def test_all_31_scenarios_quarantined_in_aggregate():
    caught = sum(check_batch(s.df, s.source_system).quarantined for s in _drift_scenarios)
    assert caught == 31


def test_zero_false_holds_in_aggregate():
    false_holds = sum(check_batch(s.df, s.source_system).quarantined for s in _clean_scenarios)
    assert false_holds == 0
