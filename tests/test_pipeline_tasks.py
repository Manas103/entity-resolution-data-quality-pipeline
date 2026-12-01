"""The orchestrated steps (erdq.pipeline_tasks) without Airflow: routing,
row accounting, the gate verdict, and publish refusing a failed verdict."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from erdq import pipeline_tasks as steps

N = 300


def _through_drift(tmp_path, **inject):
    landed = steps.ingest(tmp_path, N, 20260401, **inject)
    return landed, steps.check_drift(tmp_path)


def test_clean_run_end_to_end(tmp_path):
    landed, drift = _through_drift(tmp_path)
    assert drift["quarantined"] == [] and len(drift["clean"]) == 4
    assert drift["total_in"] == drift["total_out"] == landed["rows"]
    metrics = steps.resolve(tmp_path)
    assert metrics["records"] == landed["rows"]
    verdict = steps.check_gates(tmp_path, seed=20260401)
    assert verdict["passed"] and verdict["pii_leaks"] == 0 and verdict["lineage_complete"]
    manifest = steps.publish(tmp_path)
    assert manifest["entities"] == verdict["entities"] == metrics["clusters"]


def test_drifted_batch_goes_to_quarantine_with_every_row(tmp_path):
    landed, drift = _through_drift(tmp_path, inject_drift="unit_swap")
    assert drift["quarantined"] == ["wms"]
    quarantined = pd.read_parquet(tmp_path / "quarantine" / "wms.parquet")
    assert len(quarantined) == landed["landed"]["wms"]
    staged = sum(len(pd.read_parquet(p)) for p in (tmp_path / "staged").glob("*.parquet"))
    assert staged + len(quarantined) == landed["rows"]
    report = json.loads((tmp_path / "quarantine" / "report.json").read_text())
    assert report["reports"]["wms"]["violations"][0]["category"] == "unit_swap"


@pytest.mark.parametrize("gate,source,category", [
    ("stale", "insurance", "freshness"),
    ("incomplete", "wms", "completeness"),
    ("referential_integrity", "erp", "referential_integrity"),
])
def test_gate_failure_is_reported_and_publish_refuses(tmp_path, gate, source, category):
    _through_drift(tmp_path, inject_gate_failure=gate)
    steps.resolve(tmp_path)
    verdict = steps.check_gates(tmp_path, seed=20260401)
    assert not verdict["passed"]
    assert verdict["blocked_batches"] == [source]
    report = json.loads((tmp_path / "gates" / "report.json").read_text())
    assert {v["gate"] for v in report["batch_reports"][source]["violations"]} == {category}
    with pytest.raises(RuntimeError):
        steps.publish(tmp_path)
    assert not (tmp_path / "published").exists()


def test_unknown_injection_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        steps.ingest(tmp_path, N, 1, inject_drift="nope")
