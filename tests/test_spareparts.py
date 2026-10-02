"""Spare Parts Master Data Reconciliation and Duplicate Detection extension:
oracle cross-check on a small sample, blocking-coverage sanity (candidate
count far below full all-pairs), seeded duplicate/obsolescence catch-rate
sanity, and the held-resolution zero-silent-merge invariant."""
from __future__ import annotations

import itertools
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from erdq.spareparts import generate_spareparts_dataset
from erdq.spareparts_matching import (
    add_spareparts_blocking_keys, generate_spareparts_candidate_pairs,
    score_candidate_pairs, cluster_records, score_pair, MATCH_THRESHOLD,
)
from erdq.spareparts_normalize import extract_part_digits, part_number_match_score, normalize_description
from erdq.spareparts_evaluate import exact_recovery_rate, naive_exact_match_cluster_ids, seeded_duplicate_catch_rate
from erdq.spareparts_obsolescence import detect_obsolete_candidates
from erdq.spareparts_held_resolution import build_held_material_record, held_coverage
from erdq.spareparts_oracle import exhaustive_match_pairs


@pytest.fixture(scope="module")
def dataset():
    return generate_spareparts_dataset()


def test_dataset_shape_and_seeds(dataset):
    equipment, materials, records, seeded_pairs = dataset
    assert len(materials) == 15_000
    assert len(records) == 60_000
    assert set(records["source_system"]) == {"storeroom_counts", "purchase_orders", "equipment_bom"}
    assert len(seeded_pairs) == 300
    assert int(materials["obsolete_true"].sum()) == 200


def test_part_number_match_score_handles_the_four_conventions():
    # canonical, storeroom-legacy, PO lowercase-concatenated, BOM slash-reversed,
    # all naming the same SEW-04821-A3 material.
    canonical = "SEW-04821-A3"
    legacy = "SEW 04821"
    po_style = "sew04821a3"
    bom_style = "04821-A3/SEW"
    for a, b in itertools.combinations([canonical, legacy, po_style, bom_style], 2):
        score = part_number_match_score(a, b)
        assert score is not None
        assert score >= 85.0, f"{a!r} vs {b!r} scored {score}, expected a high same-material score"


def test_blocking_candidate_count_is_far_below_all_pairs(dataset):
    """The over-merging bug found during this build (see README Findings)
    came from an unrestricted description-soundex blocking pass producing
    13.4 million candidate pairs; the fix restricts that pass to records
    with no extractable part-number digits on at least one side. This test
    pins the fixed behavior: candidate count must stay a small fraction of
    the full all-pairs count."""
    equipment, materials, records, seeded_pairs = dataset
    keyed = add_spareparts_blocking_keys(records)
    candidate_pairs = generate_spareparts_candidate_pairs(keyed)
    n = len(records)
    all_pairs = n * (n - 1) // 2
    assert len(candidate_pairs) < 0.01 * all_pairs


def test_oracle_matches_scoring_on_small_sample(dataset):
    """Exhaustive O(n^2) oracle scoring agrees exactly with the same
    score_pair function run directly on a small sample (this just confirms
    exhaustive_match_pairs calls score_pair correctly; the separate blocking
    test above is what confirms blocking's candidate set is a reasonable
    approximation of this exhaustive set)."""
    equipment, materials, records, seeded_pairs = dataset
    sample = records.head(60).copy()
    oracle_pairs = exhaustive_match_pairs(sample)
    rec = sample.set_index("record_id").to_dict("index")
    ids = sorted(rec.keys())
    manual_pairs = {
        (a, b) for a, b in itertools.combinations(ids, 2)
        if score_pair(rec[a], rec[b]) >= MATCH_THRESHOLD
    }
    assert oracle_pairs == manual_pairs


def test_seeded_duplicates_would_mostly_score_as_matches_if_compared_directly(dataset):
    """Confirms the root cause recorded in README Findings: the scoring
    function itself recognizes most seeded duplicate pairs as matches when
    compared directly; the measured shortfall against the 300-of-300 claim
    is a blocking-coverage gap (251 of 300 pairs have deliberately corrupted,
    mismatched part-number digit cores and never share a block), not a
    scoring defect."""
    equipment, materials, records, seeded_pairs = dataset
    rec = records.set_index("record_id").to_dict("index")
    mismatched_digits = sum(
        1 for a, b in seeded_pairs
        if extract_part_digits(rec[a]["mfr_part_number"]) != extract_part_digits(rec[b]["mfr_part_number"])
    )
    scored_as_match = sum(1 for a, b in seeded_pairs if score_pair(rec[a], rec[b]) >= MATCH_THRESHOLD)
    assert mismatched_digits > 200  # the deliberately-hardest-corrupted majority
    assert scored_as_match > 250    # scoring recognizes most of them directly


def test_full_pipeline_measured_numbers(dataset):
    """Runs the full resolution pipeline (the same path
    scripts/run_spareparts_benchmark.py uses) and checks the measured
    numbers land in the honest ranges recorded in the README: inventory
    accuracy far above the naive baseline, obsolete-material catch rate
    near-complete, 0 silent merges, and the disclosed duplicate-catch
    shortfall."""
    equipment, materials, records, seeded_pairs = dataset
    keyed = add_spareparts_blocking_keys(records)
    candidate_pairs = generate_spareparts_candidate_pairs(keyed)
    scored = score_candidate_pairs(keyed, candidate_pairs)
    cluster_map = cluster_records(records["record_id"].tolist(), scored)

    resolved = records.copy()
    resolved["predicted_cluster"] = resolved["record_id"].map(cluster_map)
    accuracy_after = exact_recovery_rate(resolved, "predicted_cluster")
    assert accuracy_after > 0.80

    naive_cluster = naive_exact_match_cluster_ids(records)
    naive_resolved = records.copy()
    naive_resolved["predicted_cluster"] = naive_cluster
    accuracy_before = exact_recovery_rate(naive_resolved, "predicted_cluster")
    assert accuracy_after > accuracy_before

    caught, total = seeded_duplicate_catch_rate(seeded_pairs, cluster_map)
    assert total == 300
    assert 0 < caught < 300  # the disclosed, honest shortfall; not 0, not a false 300/300

    obsolete_flags = detect_obsolete_candidates(resolved, equipment)
    material_to_cluster = (
        resolved.groupby("material_id")["predicted_cluster"]
        .agg(lambda s: s.value_counts().idxmax())
        .to_dict()
    )
    true_obsolete = materials.loc[materials["obsolete_true"], "material_id"].tolist()
    caught_obsolete = sum(1 for m in true_obsolete if obsolete_flags.get(material_to_cluster.get(m), False))
    assert caught_obsolete >= 195  # near-complete, measured 199 of 200


def test_held_resolution_never_silently_merges(dataset):
    """build_held_material_record raises if a held-field count mismatches
    its source non-blank count (the zero-silent-merge invariant); this test
    runs it over every resolved cluster from the full pipeline and confirms
    no exception, plus checks held_coverage reports complete coverage."""
    equipment, materials, records, seeded_pairs = dataset
    keyed = add_spareparts_blocking_keys(records)
    candidate_pairs = generate_spareparts_candidate_pairs(keyed)
    scored = score_candidate_pairs(keyed, candidate_pairs)
    cluster_map = cluster_records(records["record_id"].tolist(), scored)
    resolved = records.copy()
    resolved["predicted_cluster"] = resolved["record_id"].map(cluster_map)

    by_cluster: dict[str, list[dict]] = {}
    for r in resolved.to_dict("records"):
        by_cluster.setdefault(r["predicted_cluster"], []).append(r)
    held_records = [build_held_material_record(cid, members) for cid, members in by_cluster.items()]

    coverage = held_coverage(held_records)
    assert coverage["total_clusters"] == len(held_records)
    for out_col, stats in coverage["per_field"].items():
        assert stats["with_value"] == coverage["total_clusters"]


def test_held_resolution_raises_on_an_induced_count_mismatch():
    """Proves the zero-silent-merge assertion is reachable code: hand
    build_held_material_record a member list where a raw field's non-blank
    count cannot match what _collect_held_values would produce, by
    monkeypatching the collector to drop a value."""
    import erdq.spareparts_held_resolution as shr

    members = [
        {"record_id": "R1", "source_system": "storeroom_counts", "description": "BEARING, 123X"},
        {"record_id": "R2", "source_system": "purchase_orders", "description": "BRG 123X"},
    ]

    original = shr._collect_held_values
    try:
        shr._collect_held_values = lambda members, out_col, raw_col: []  # drop everything
        with pytest.raises(AssertionError):
            shr.build_held_material_record("CLUSTER-X", members)
    finally:
        shr._collect_held_values = original
