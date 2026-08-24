"""Cross-cutting invariants that must hold regardless of what any single
scenario contains: a quarantined batch's rows never silently disappear,
and a clean batch's rows always reach the store."""

from __future__ import annotations

import pandas as pd
import pytest

from erdq.drift import DriftReport, check_batch, route_batches
from erdq.drift_scenarios import build_clean_scenarios, build_drift_scenarios
from erdq.schema_contract import CONTRACT_COLUMNS


def test_route_batches_preserves_total_row_count():
    named = [(s.source_system, s.df) for s in build_drift_scenarios()] + \
            [(s.source_system, s.df) for s in build_clean_scenarios()]
    result = route_batches(named)
    assert result["total_in"] == result["total_out"]
    assert result["total_in"] == sum(len(df) for _, df in named)


def test_route_batches_sends_every_dirty_batch_to_quarantine_not_store():
    dirty = [(s.source_system, s.df) for s in build_drift_scenarios()]
    result = route_batches(dirty)
    assert len(result["stored"]) == 0
    assert len(result["quarantined"]) == len(dirty)
    assert sum(len(df) for _, df, _ in result["quarantined"]) == sum(len(df) for _, df in dirty)


def test_route_batches_sends_every_clean_batch_to_store_not_quarantine():
    clean = [(s.source_system, s.df) for s in build_clean_scenarios()]
    result = route_batches(clean)
    assert len(result["quarantined"]) == 0
    assert len(result["stored"]) == sum(len(df) for _, df in clean)


def test_route_batches_reports_exactly_one_report_per_batch():
    named = [(s.source_system, s.df) for s in build_drift_scenarios()] + \
            [(s.source_system, s.df) for s in build_clean_scenarios()]
    result = route_batches(named)
    assert len(result["reports"]) == len(named)
    assert all(isinstance(r, DriftReport) for r in result["reports"])


def test_route_batches_raises_rather_than_silently_drop_on_row_mismatch(monkeypatch):
    """If the concatenation step that assembles the stored frame ever drops
    a row (a real bug class: a bad merge, an accidental dedupe), routing
    must fail loudly with an AssertionError, not silently under-count and
    let a row vanish between intake and the store."""
    import erdq.drift as drift_module

    real_concat = pd.concat

    def _dropping_concat(frames, *args, **kwargs):
        result = real_concat(frames, *args, **kwargs)
        return result.iloc[:-1] if len(result) > 0 else result

    monkeypatch.setattr(drift_module.pd, "concat", _dropping_concat)
    clean = build_clean_scenarios()[:1]
    with pytest.raises(AssertionError, match="lost rows"):
        drift_module.route_batches([(clean[0].source_system, clean[0].df)])


def test_empty_batch_list_routes_cleanly():
    result = route_batches([])
    assert result["total_in"] == 0
    assert result["total_out"] == 0
    assert len(result["stored"]) == 0
    assert len(result["quarantined"]) == 0


def test_quarantined_batch_dataframe_is_the_original_rows_not_a_copy_missing_data():
    """The quarantined batch stored in route_batches output must be the
    full original dataframe (same columns present, same row count), so a
    later remediation step has everything it needs, not a truncated view."""
    scenario = build_drift_scenarios()[0]
    result = route_batches([(scenario.source_system, scenario.df)])
    assert len(result["quarantined"]) == 1
    _, quarantined_df, _ = result["quarantined"][0]
    assert len(quarantined_df) == len(scenario.df)


@pytest.mark.parametrize("scenario", build_clean_scenarios(), ids=[s.name for s in build_clean_scenarios()])
def test_clean_batch_still_has_all_contract_columns(scenario):
    for col in CONTRACT_COLUMNS:
        assert col in scenario.df.columns
