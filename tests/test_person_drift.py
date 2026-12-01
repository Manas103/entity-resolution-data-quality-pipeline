"""Every seeded person-side schema-drift scenario must be caught; every
clean batch must not be. The person-side analog of tests/test_drift.py,
the direct test of "31 of 31 quarantined" for the four customer
source feeds."""

from __future__ import annotations

import pytest

from erdq.person_drift import check_batch
from erdq.person_drift_scenarios import (
    TOTAL_PERSON_DRIFT_SCENARIOS,
    build_person_clean_scenarios,
    build_person_drift_scenarios,
)

_drift_scenarios = build_person_drift_scenarios()
_clean_scenarios = build_person_clean_scenarios()


def test_exactly_31_person_drift_scenarios_are_defined():
    assert len(_drift_scenarios) == 31
    assert TOTAL_PERSON_DRIFT_SCENARIOS == 31


def test_scenarios_cover_all_three_categories():
    categories = {s.category for s in _drift_scenarios}
    assert categories == {"renamed_column", "changed_type", "unit_swap"}


@pytest.mark.parametrize("scenario", _drift_scenarios, ids=[s.name for s in _drift_scenarios])
def test_seeded_person_drift_scenario_is_quarantined(scenario):
    report = check_batch(scenario.df, scenario.source_system)
    assert report.quarantined, f"{scenario.name} was not quarantined"
    categories = {v.category for v in report.violations}
    assert scenario.category in categories, (
        f"{scenario.name} was quarantined but not for the seeded category "
        f"{scenario.category!r} (got {categories!r})"
    )


@pytest.mark.parametrize("scenario", _clean_scenarios, ids=[s.name for s in _clean_scenarios])
def test_clean_person_batch_is_not_quarantined(scenario):
    report = check_batch(scenario.df, scenario.source_system)
    assert not report.quarantined, f"{scenario.name} was falsely held"


def test_all_31_person_scenarios_quarantined_in_aggregate():
    caught = sum(check_batch(s.df, s.source_system).quarantined for s in _drift_scenarios)
    assert caught == 31


def test_zero_false_holds_in_aggregate():
    held = sum(check_batch(s.df, s.source_system).quarantined for s in _clean_scenarios)
    assert held == 0
