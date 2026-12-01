#!/usr/bin/env python
"""Runs the full 200,000-record, 4-source entity-resolution pipeline and
prints measured precision and recall against the seeded ground truth.

    python scripts/run_entity_resolution_benchmark.py

Stages, each timed separately:
  1. generate the synthetic dataset (50,000 true entities, 200,000 records
     across wms/erp/utility/insurance)
  2. block with DuckDB (state+zip3 union state+street-number)
  3. score every candidate pair and cluster with union-find
  4. compare predicted clusters to the seeded entity_id ground truth,
     pairwise, and print precision/recall

This is the only place in the repo that runs the pipeline at full scale;
tests run the same code against small samples instead.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb

from erdq.blocking import add_blocking_keys, generate_candidate_pairs
from erdq.evaluate import precision_recall, predicted_pairs, true_pairs
from erdq.generator import generate_dataset
from erdq.matcher import cluster_records, score_candidate_pairs

SEED = 20260401


def main() -> None:
    t0 = time.perf_counter()
    entities, records = generate_dataset(seed=SEED)
    t1 = time.perf_counter()
    print(f"generated {len(entities):,} true entities, {len(records):,} source records "
          f"across {records['source_system'].nunique()} systems in {t1 - t0:.2f}s")
    for source, count in records["source_system"].value_counts().items():
        print(f"  {source}: {count:,} records")

    records_with_keys = add_blocking_keys(records)
    con = duckdb.connect()
    t2 = time.perf_counter()
    candidate_pairs = generate_candidate_pairs(records_with_keys, con=con)
    t3 = time.perf_counter()
    naive_pairs = len(records) * (len(records) - 1) // 2
    print(f"\nblocking (DuckDB, state+zip3 union state+street-number): "
          f"{len(candidate_pairs):,} candidate pairs in {t3 - t2:.2f}s "
          f"(naive all-pairs would be {naive_pairs:,}, a "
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
    print(f"clustered into {n_clusters:,} predicted entities in {t7 - t6:.2f}s "
          f"(true entity count seeded: {len(entities):,})")

    truth = true_pairs(records)
    predicted = predicted_pairs(cluster_map)
    metrics = precision_recall(truth, predicted)

    print("\n=== entity resolution result ===")
    print(f"true match pairs (ground truth):      {metrics['true_pair_count']:,}")
    print(f"predicted match pairs:                 {metrics['predicted_pair_count']:,}")
    print(f"true positive pairs:                   {metrics['true_positive_pairs']:,}")
    print(f"false positive pairs:                  {metrics['false_positive_pairs']:,}")
    print(f"false negative pairs:                  {metrics['false_negative_pairs']:,}")
    print(f"PRECISION: {metrics['precision'] * 100:.2f}%")
    print(f"RECALL:    {metrics['recall'] * 100:.2f}%")
    # where the misses come from: the utility source names 40% of its
    # records "{city} DC #{n}", which shares almost no text with the other
    # sources' street-based names
    fn = truth - predicted
    city_style = {
        rid for rid, src, name, city in zip(records["record_id"], records["source_system"],
                                            records["facility_name"], records["city"])
        if src == "utility" and re.fullmatch(re.escape(city) + r" DC #\d+", name)
    }
    fn_city = sum(1 for a, b in fn if a in city_style or b in city_style)
    print(f"false negative pairs with a city-style utility name on either side: "
          f"{fn_city:,} of {len(fn):,} ({100 * fn_city / max(1, len(fn)):.1f}%)")

    total_t = time.perf_counter() - t0
    print(f"\ntotal wall time: {total_t:.2f}s")


if __name__ == "__main__":
    main()
