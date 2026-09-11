#!/usr/bin/env python
"""Runs the offender-side drift quarantine and held-field governance
measurements the README reports, the person-side analog of
run_schema_drift_benchmark.py and run_governance_benchmark.py combined
into one script since both stages here are fast enough not to need
separate runs.

    python scripts/run_offender_drift_and_governance_benchmark.py

Stage 1: the 31 seeded offender schema-drift scenarios (11 renamed
columns, 10 changed types, 10 silent unit swaps) plus 20 clean batches,
through erdq.offender_drift.check_batch.

Stage 2: held-field resolution over a real resolved clustering. Reuses
the full 200,000-record / 4-feed offender pipeline (same blocking,
scoring, clustering code as run_offender_resolution_benchmark.py) to get
real predicted clusters, builds a HeldOffenderRecord for every cluster,
and scans every masked held value for the raw source string it was
masked from, reporting 0 leaks.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb

from erdq.held_resolution import HELD_FIELDS, build_held_record, held_coverage
from erdq.offender import generate_offender_dataset
from erdq.offender_drift import check_batch
from erdq.offender_drift_scenarios import build_offender_clean_scenarios, build_offender_drift_scenarios
from erdq.offender_matching import add_offender_blocking_keys, cluster_records, generate_offender_candidate_pairs, score_candidate_pairs

SEED = 20260601


def run_drift_stage() -> None:
    drift_scenarios = build_offender_drift_scenarios()
    clean_scenarios = build_offender_clean_scenarios()

    print(f"=== {len(drift_scenarios)} seeded offender drift scenarios ===")
    caught_by_category: dict[str, list[int]] = {}
    caught = 0
    for s in drift_scenarios:
        report = check_batch(s.df, s.source_system)
        caught_by_category.setdefault(s.category, [0, 0])
        caught_by_category[s.category][1] += 1
        status = "QUARANTINED" if report.quarantined else "MISSED"
        if report.quarantined:
            caught += 1
            caught_by_category[s.category][0] += 1
        print(f"  [{status:>11}] {s.name:45s} ({s.source_system}) -> {report.summary()}")

    print(f"\nquarantined {caught} of {len(drift_scenarios)} seeded offender drift scenarios")
    for category, (hit, total) in sorted(caught_by_category.items()):
        print(f"  {category}: {hit}/{total}")

    print(f"\n=== {len(clean_scenarios)} clean offender batches (false-hold check) ===")
    false_holds = 0
    for s in clean_scenarios:
        report = check_batch(s.df, s.source_system)
        if report.quarantined:
            false_holds += 1
            print(f"  FALSE HOLD: {s.name} ({s.source_system}) -> {report.summary()}")
    print(f"clean batches falsely held: {false_holds} / {len(clean_scenarios)}")

    print("\n=== summary: stage 1 ===")
    print(f"QUARANTINED {caught} OF {len(drift_scenarios)} SEEDED OFFENDER SCHEMA DRIFTS")
    print(f"FALSE HOLDS: {false_holds}")


def run_governance_stage() -> None:
    print("\n=== stage 2: held-field resolution + PII leak scan (full 200,000-record run) ===")
    t0 = time.perf_counter()
    offenders, records = generate_offender_dataset(seed=SEED)
    records_with_keys = add_offender_blocking_keys(records)
    con = duckdb.connect()
    candidate_pairs = generate_offender_candidate_pairs(records_with_keys, con=con)
    con.close()
    scored = score_candidate_pairs(records, candidate_pairs)
    cluster_map = cluster_records(records["record_id"].tolist(), scored)
    t1 = time.perf_counter()
    n_clusters = len(set(cluster_map.values()))
    print(f"resolved {len(records):,} records into {n_clusters:,} predicted offenders in {t1 - t0:.2f}s "
          f"(reusing run_offender_resolution_benchmark.py's own pipeline and MATCH_THRESHOLD)")

    all_rows = records.to_dict("records")
    row_by_record_id = {row["record_id"]: row for row in all_rows}
    records_by_cluster: dict[str, list[dict]] = {}
    for record_id, cluster_id in cluster_map.items():
        records_by_cluster.setdefault(cluster_id, []).append(row_by_record_id[record_id])

    t2 = time.perf_counter()
    held_records = [
        build_held_record(cluster_id, members) for cluster_id, members in records_by_cluster.items()
    ]
    t3 = time.perf_counter()
    print(f"built {len(held_records):,} held offender records in {t3 - t2:.2f}s")

    coverage = held_coverage(held_records)
    print("\nheld-field coverage (fraction of clusters with at least one held value, and how many disagree):")
    for out_col, _ in HELD_FIELDS:
        stats = coverage["per_field"][out_col]
        print(f"  {out_col:16s} with_value={stats['with_value']:>7,}  with_disagreement={stats['with_disagreement']:>7,}")

    print("\n=== PII leak scan ===")
    raw_values = set()
    for row in all_rows:
        for col in ("name", "phone", "date_of_birth"):
            v = row.get(col)
            if v not in (None, ""):
                raw_values.add(str(v))

    leaks = 0
    leak_examples = []
    for rec in held_records:
        for out_col, _ in HELD_FIELDS:
            for hv in rec.held_fields.get(out_col, []):
                if str(hv.value) in raw_values:
                    leaks += 1
                    if len(leak_examples) < 3:
                        leak_examples.append((rec.cluster_id, out_col, hv.value))

    print(f"held offender records scanned: {len(held_records):,}")
    print(f"raw personal-identifier strings checked against: {len(raw_values):,}")
    print(f"PII LEAKS FOUND: {leaks}")
    if leak_examples:
        print(f"examples: {leak_examples}")

    total_t = time.perf_counter() - t0
    print(f"\ntotal wall time: {total_t:.2f}s")


def main() -> None:
    run_drift_stage()
    run_governance_stage()


if __name__ == "__main__":
    main()
