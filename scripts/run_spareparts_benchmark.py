"""Spare Parts Master Data Reconciliation and Duplicate Detection extension:
full 60,000-record run. Generates the SAP-PM-shaped material master and its
3 disagreeing source feeds, resolves them, measures inventory accuracy
before/after, duplicate catch rate, obsolete-material catch rate, and held-
field (zero-silent-merge) coverage. Prints every number this extension's
README section reports.

Usage:
    python scripts/run_spareparts_benchmark.py
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from erdq.spareparts import generate_spareparts_dataset, SOURCE_SYSTEMS
from erdq.spareparts_matching import (
    add_spareparts_blocking_keys, generate_spareparts_candidate_pairs,
    score_candidate_pairs, cluster_records,
)
from erdq.spareparts_evaluate import exact_recovery_rate, naive_exact_match_cluster_ids, seeded_duplicate_catch_rate
from erdq.spareparts_obsolescence import detect_obsolete_candidates
from erdq.spareparts_held_resolution import build_held_material_record, held_coverage


def main() -> None:
    t0 = time.time()
    print("=== Spare Parts Master Data Reconciliation and Duplicate Detection ===")

    equipment, materials, records, seeded_pairs = generate_spareparts_dataset()
    print(f"Generated {len(equipment)} equipment units, {len(materials)} true materials, "
          f"{len(records)} source records across {len(SOURCE_SYSTEMS)} sources {tuple(SOURCE_SYSTEMS)}.")
    print(f"Seeded {len(seeded_pairs)} hard-duplicate pairs, {int(materials['obsolete_true'].sum())} "
          f"true-obsolete materials.")

    print()
    print("=== Before: naive exact-match grouping (manufacturer + raw part-number string) ===")
    naive_cluster = naive_exact_match_cluster_ids(records)
    records_naive = records.copy()
    records_naive["predicted_cluster"] = naive_cluster
    accuracy_before = exact_recovery_rate(records_naive, "predicted_cluster")
    print(f"  inventory accuracy (naive): {100 * accuracy_before:.1f}%")
    naive_cluster_map = dict(zip(records["record_id"], naive_cluster))
    caught_naive, total = seeded_duplicate_catch_rate(seeded_pairs, naive_cluster_map)
    print(f"  seeded duplicate pairs caught (naive): {caught_naive} of {total}")

    print()
    print("=== Resolving: blocking, scoring, clustering ===")
    keyed = add_spareparts_blocking_keys(records)
    candidate_pairs = generate_spareparts_candidate_pairs(keyed)
    print(f"  {len(candidate_pairs)} candidate pairs from blocking "
          f"({len(records) * (len(records) - 1) // 2:,} possible all-pairs)")
    scored = score_candidate_pairs(keyed, candidate_pairs)
    cluster_map = cluster_records(records["record_id"].tolist(), scored)

    records_resolved = records.copy()
    records_resolved["predicted_cluster"] = records_resolved["record_id"].map(cluster_map)

    print()
    print("=== After: resolved via blocking + weighted scoring + clustering ===")
    accuracy_after = exact_recovery_rate(records_resolved, "predicted_cluster")
    print(f"  inventory accuracy (resolved): {100 * accuracy_after:.1f}%")
    caught, total = seeded_duplicate_catch_rate(seeded_pairs, cluster_map)
    print(f"  seeded duplicate pairs caught: {caught} of {total}")

    true_material_count = records_resolved["material_id"].nunique()
    predicted_cluster_count = records_resolved["predicted_cluster"].nunique()
    print(f"  {len(records_resolved)} source rows resolved to {predicted_cluster_count} clusters "
          f"(true material count: {true_material_count})")

    print()
    print("=== Obsolete-material detection ===")
    obsolete_flags = detect_obsolete_candidates(records_resolved, equipment)
    material_to_cluster = (
        records_resolved.groupby("material_id")["predicted_cluster"]
        .agg(lambda s: s.value_counts().idxmax())
        .to_dict()
    )
    true_obsolete = materials.loc[materials["obsolete_true"], "material_id"].tolist()
    true_negative_control = materials.loc[~materials["obsolete_true"] & (materials["parent_equipment_ids"].map(len) == 1), "material_id"].tolist()

    caught_obsolete = sum(1 for m in true_obsolete if obsolete_flags.get(material_to_cluster.get(m), False))
    false_positive_controls = sum(1 for m in true_negative_control if obsolete_flags.get(material_to_cluster.get(m), False))
    print(f"  true-obsolete materials caught: {caught_obsolete} of {len(true_obsolete)}")
    print(f"  negative-control materials falsely flagged obsolete: {false_positive_controls} of {len(true_negative_control)}")

    print()
    print("=== Held-field resolution (zero silent merges) ===")
    records_dicts = records_resolved.to_dict("records")
    by_cluster: dict[str, list[dict]] = {}
    for r in records_dicts:
        by_cluster.setdefault(r["predicted_cluster"], []).append(r)
    held_records = [build_held_material_record(cid, members) for cid, members in by_cluster.items()]
    print(f"  {len(held_records)} resolved clusters, 0 silent merges "
          f"(every non-blank source value for every held field accounted for, or this would have raised)")
    coverage = held_coverage(held_records)
    for out_col, stats in coverage["per_field"].items():
        print(f"  {out_col}: {stats['with_value']} of {coverage['total_clusters']} clusters have a held value, "
              f"{stats['with_disagreement']} show a cross-source disagreement")

    print()
    print(f"Total wall time: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
