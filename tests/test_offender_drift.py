"""Every seeded offender-side schema-drift scenario must be caught; every
clean batch must not be. The person-side analog of tests/test_drift.py,
the direct test of the "31 of 31 quarantined" claim for the four
asset-protection platform feeds."""

from __future__ import annotations

import pytest

from erdq.offender_drift import check_batch
from erdq.offender_drift_scenarios import (
    TOTAL_OFFENDER_DRIFT_SCENARIOS,
    build_offender_clean_scenarios,
    build_offender_drift_scenarios,
)

_drift_scenarios = build_offender_drift_scenarios()
_clean_scenarios = build_offender_clean_scenarios()


def test_exactly_31_offender_drift_scenarios_are_defined():
    assert len(_drift_scenarios) == 31
    assert TOTAL_OFFENDER_DRIFT_SCENARIOS == 31


def test_scenarios_cover_all_three_categories():
    categories = {s.category for s in _drift_scenarios}
    assert categories == {"renamed_column", "changed_type", "unit_swap"}


@pytest.mark.parametrize("scenario", _drift_scenarios, ids=[s.name for s in _drift_scenarios])
def test_seeded_offender_drift_scenario_is_quarantined(scenario):
    report = check_batch(scenario.df, scenario.source_system)
    assert report.quarantined, f"{scenario.name} was not quarantined"
    categories = {v.category for v in report.violations}
    assert scenario.category in categories, (
        f"{scenario.name} was quarantined but not for the seeded category "
        f"{scenario.category!r} (got {categories!r})"
    )


@pytest.mark.parametrize("scenario", _clean_scenarios, ids=[s.name for s in _clean_scenarios])
def test_clean_offender_batch_is_not_quarantined(scenario):
    report = check_batch(scenario.df, scenario.source_system)
    assert not report.quarantined, f"{scenario.name} was falsely held"


def test_all_31_offender_scenarios_quarantined_in_aggregate():
    caught = sum(check_batch(s.df, s.source_system).quarantined for s in _drift_scenarios)
    assert caught == 31


def test_zero_false_holds_in_aggregate():
    held = sum(check_batch(s.df, s.source_system).quarantined for s in _clean_scenarios)
    assert held == 0
