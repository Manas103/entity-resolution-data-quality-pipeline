"""Cross-cutting invariants for the publish-gate router, the same
guarantees test_invariants.py holds drift.route_batches to: a blocked
batch's rows never silently disappear, and a clean batch's rows always
reach publish."""

from __future__ import annotations

import pandas as pd
import pytest

from erdq.contacts import AS_OF
from erdq.gate_scenarios import build_clean_gate_scenarios, build_gate_scenarios
from erdq.gates import GateReport, route_batches


def test_route_batches_preserves_total_row_count():
    named = [(s.source_system, s.df) for s in build_gate_scenarios()] + \
            [(s.source_system, s.df) for s in build_clean_gate_scenarios()]
    result = route_batches(named, AS_OF)
    assert result["total_in"] == result["total_out"]
    assert result["total_in"] == sum(len(df) for _, df in named)


def test_route_batches_sends_every_violating_batch_to_blocked_not_published():
    dirty = [(s.source_system, s.df) for s in build_gate_scenarios()]
    result = route_batches(dirty, AS_OF)
    assert len(result["published"]) == 0
    assert len(result["blocked"]) == len(dirty)


def test_route_batches_sends_every_clean_batch_to_published_not_blocked():
    clean = [(s.source_system, s.df) for s in build_clean_gate_scenarios()]
    result = route_batches(clean, AS_OF)
    assert len(result["blocked"]) == 0
    assert len(result["published"]) == sum(len(df) for _, df in clean)


def test_route_batches_reports_exactly_one_report_per_batch():
    named = [(s.source_system, s.df) for s in build_gate_scenarios()] + \
            [(s.source_system, s.df) for s in build_clean_gate_scenarios()]
    result = route_batches(named, AS_OF)
    assert len(result["reports"]) == len(named)
    assert all(isinstance(r, GateReport) for r in result["reports"])


def test_route_batches_raises_rather_than_silently_drop_on_row_mismatch(monkeypatch):
    import erdq.gates as gates_module

    real_concat = pd.concat

    def _dropping_concat(frames, *args, **kwargs):
        result = real_concat(frames, *args, **kwargs)
        return result.iloc[:-1] if len(result) > 0 else result

    monkeypatch.setattr(gates_module.pd, "concat", _dropping_concat)
    clean = build_clean_gate_scenarios()[:1]
    with pytest.raises(AssertionError, match="lost rows"):
        gates_module.route_batches([(clean[0].source_system, clean[0].df)], AS_OF)


def test_empty_batch_list_routes_cleanly():
    result = route_batches([], AS_OF)
    assert result["total_in"] == 0
    assert result["total_out"] == 0
