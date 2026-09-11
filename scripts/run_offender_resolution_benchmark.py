#!/usr/bin/env python
"""Runs the full 200,000-record, 4-platform-feed offender resolution
pipeline and prints measured precision and recall against the seeded
offender_id ground truth, the person-side analog of
scripts/run_entity_resolution_benchmark.py.

    python scripts/run_offender_resolution_benchmark.py

Ground truth here is the true offender_id every record was generated
from (erdq/offender.py), never the oracle: the oracle
(erdq/offender_oracle.py) is a check on blocking coverage, used only in
tests, and is not itself a source of truth (see the "Asset Protection
Extension" section of the README for why: the 36x36 synthetic name pool
means the oracle's own naive similarity scorer sometimes agrees two
different true offenders who share a last name are a match, which is not
what this benchmark measures).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb

from erdq.evaluate import cluster_precision_recall
from erdq.offender import generate_offender_dataset
from erdq.offender_matching import add_offender_blocking_keys, cluster_records, generate_offender_candidate_pairs, score_candidate_pairs

SEED = 20260601


def main() -> None:
    t0 = time.perf_counter()
    offenders, records = generate_offender_dataset(seed=SEED)
    t1 = time.perf_counter()
    print(f"generated {len(offenders):,} true offenders, {len(records):,} platform-feed records "
          f"across {records['source_system'].nunique()} systems in {t1 - t0:.2f}s")
    for source, count in records["source_system"].value_counts().items():
        print(f"  {source}: {count:,} records")

    records_with_keys = add_offender_blocking_keys(records)
    con = duckdb.connect()
    t2 = time.perf_counter()
    candidate_pairs = generate_offender_candidate_pairs(records_with_keys, con=con)
    t3 = time.perf_counter()
    naive_pairs = len(records) * (len(records) - 1) // 2
    print(f"\nblocking (DuckDB, last-name-soundex+initial+birth-decade, "
          f"phone-last4, surname-only fallback): {len(candidate_pairs):,} candidate "
          f"pairs in {t3 - t2:.2f}s (naive all-pairs would be {naive_pairs:,}, a "
          f"{naive_pairs / max(1, len(candidate_pairs)):,.0f}x reduction)")
    con.close()

    t4 = time.perf_counter()
    scored = score_candidate_pairs(records, candidate_pairs)
    t5 = time.perf_counter()
    print(f"scored {len(scored):,} candidate pairs in {t5 - t4:.2f}s")

    t6 = time.perf_counter()
    cluster_map = cluster_records(records["record_id"].tolist(), scored)
    t7 = time.perf_counter()
    n_clusters = len(set(cluster_map.values()))
    print(f"clustered into {n_clusters:,} predicted offenders in {t7 - t6:.2f}s "
          f"(true offender count seeded: {len(offenders):,})")

    pred_ids = records["record_id"].map(cluster_map)
    metrics = cluster_precision_recall(records["offender_id"], pred_ids)

    print("\n=== offender resolution result ===")
    print(f"true match pairs (ground truth):      {metrics['true_pair_count']:,}")
    print(f"predicted match pairs:                 {metrics['predicted_pair_count']:,}")
    print(f"true positive pairs:                   {metrics['true_positive_pairs']:,}")
    print(f"false positive pairs:                  {metrics['false_positive_pairs']:,}")
    print(f"false negative pairs:                  {metrics['false_negative_pairs']:,}")
    print(f"PRECISION: {metrics['precision'] * 100:.4f}%")
    print(f"RECALL:    {metrics['recall'] * 100:.4f}%")
    total_t = time.perf_counter() - t0
    print(f"\ntotal wall time: {total_t:.2f}s")


if __name__ == "__main__":
    main()
