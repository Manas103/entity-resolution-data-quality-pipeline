#!/usr/bin/env python
"""Runs the facility entity-resolution pipeline through both execution paths
on the same input and checks that they agree, at full scale by default.

    python scripts/run_spark_entity_resolution_benchmark.py            # 200,000 records
    python scripts/run_spark_entity_resolution_benchmark.py --entities 3000

Python path: DuckDB blocking, per-pair scoring in one process, union-find.
Spark path:  erdq.spark_pipeline (native-SQL blocking keys and joins,
             mapInPandas scoring, min-label-propagation connected
             components), local mode.

Prints the machine and Spark settings, per-stage timings for both paths,
and the parity checks: candidate-pair set, every pair's score, cluster
partition, precision/recall. Exits non-zero if any parity check fails.
Timings are wall-clock on whatever machine runs this; the counts are
deterministic.
"""

from __future__ import annotations

import argparse
import os
import platform
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb
import pandas as pd

from erdq import spark_pipeline as sp
from erdq.blocking import add_blocking_keys, generate_candidate_pairs
from erdq.evaluate import cluster_precision_recall
from erdq.generator import generate_dataset, generate_sample_dataset
from erdq.matcher import cluster_records, score_candidate_pairs

SEED = 20260401


def machine_info() -> list[str]:
    lines = [f"platform: {platform.platform()}", f"python: {platform.python_version()}"]
    try:
        with open("/proc/cpuinfo") as fh:
            models = [ln.split(":", 1)[1].strip() for ln in fh if ln.startswith("model name")]
        lines.append(f"cpu: {models[0]} ({len(models)} logical CPUs visible)")
    except OSError:
        lines.append(f"cpu: {platform.processor()} ({os.cpu_count()} logical CPUs)")
    try:
        with open("/proc/meminfo") as fh:
            total = next(ln for ln in fh if ln.startswith("MemTotal")).split()[1]
        lines.append(f"memory visible to this OS: {int(total) / 1024 / 1024:.1f} GiB")
    except (OSError, StopIteration):
        pass
    return lines


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--entities", type=int, default=0, help="sample size; 0 = the full 50,000-entity / 200,000-record set")
    ap.add_argument("--master", default=sp.DEFAULT_MASTER)
    ap.add_argument("--driver-memory", default=sp.DEFAULT_DRIVER_MEMORY)
    ap.add_argument("--shuffle-partitions", type=int, default=sp.DEFAULT_SHUFFLE_PARTITIONS)
    args = ap.parse_args()

    print("=== machine ===")
    for line in machine_info():
        print(line)

    t0 = time.perf_counter()
    if args.entities:
        _, records = generate_sample_dataset(args.entities, seed=SEED)
    else:
        _, records = generate_dataset(seed=SEED)
    print(f"\ngenerated {len(records):,} records in {time.perf_counter() - t0:.2f}s")
    ids = records["record_id"].tolist()
    truth = records.set_index("record_id")["entity_id"].loc[ids]

    print("\n=== python path ===")
    t = time.perf_counter()
    con = duckdb.connect()
    py_pairs = generate_candidate_pairs(add_blocking_keys(records), con=con)
    con.close()
    tb = time.perf_counter() - t
    t = time.perf_counter()
    py_scored = score_candidate_pairs(records, py_pairs)
    ts = time.perf_counter() - t
    t = time.perf_counter()
    py_clusters = cluster_records(ids, py_scored)
    tc = time.perf_counter() - t
    print(f"blocking (DuckDB):    {len(py_pairs):,} candidate pairs in {tb:.2f}s")
    print(f"scoring:              {ts:.2f}s")
    print(f"clustering:           {tc:.2f}s")
    print(f"total:                {tb + ts + tc:.2f}s")

    print("\n=== spark path ===")
    t = time.perf_counter()
    spark = sp.get_spark("erdq-benchmark", master=args.master, driver_memory=args.driver_memory,
                         shuffle_partitions=args.shuffle_partitions)
    startup = time.perf_counter() - t
    for k, v in sp.spark_versions(spark).items():
        print(f"{k}: {v}")
    print(f"session startup:      {startup:.2f}s")
    out = sp.resolve(spark, records)
    tm = out["timings"]
    print(f"load records:         {tm['load']:.2f}s")
    print(f"blocking (Spark):     {out['n_candidate_pairs']:,} candidate pairs in {tm['blocking']:.2f}s")
    print(f"scoring:              {tm['scoring']:.2f}s")
    print(f"clustering:           {tm['clustering']:.2f}s ({out['cc_rounds']} label-propagation rounds)")
    print(f"total (excl. startup): {sum(tm.values()):.2f}s")

    print("\n=== parity ===")
    sk_pairs = out["scored"].toPandas()
    spark.stop()
    py_set = set(zip(py_pairs["record_id_a"], py_pairs["record_id_b"]))
    sk_set = set(zip(sk_pairs["record_id_a"], sk_pairs["record_id_b"]))
    pairs_ok = py_set == sk_set
    print(f"candidate pairs: python {len(py_set):,}, spark {len(sk_set):,}, "
          f"only-python {len(py_set - sk_set):,}, only-spark {len(sk_set - py_set):,} -> {'IDENTICAL' if pairs_ok else 'DIFFER'}")

    merged = py_scored.merge(sk_pairs, on=["record_id_a", "record_id_b"], suffixes=("_py", "_spark"))
    max_diff = float((merged["score_py"] - merged["score_spark"]).abs().max()) if len(merged) else 0.0
    scores_ok = len(merged) == len(py_scored) and max_diff == 0.0
    print(f"scores: {len(merged):,} pairs compared, max |python - spark| = {max_diff} -> {'IDENTICAL' if scores_ok else 'DIFFER'}")

    py_c = sp.canonical_clusters(py_clusters)
    sk_c = sp.canonical_clusters(out["cluster_map"])
    clusters_ok = py_c == sk_c
    print(f"clusters: python {len(set(py_c.values())):,}, spark {len(set(sk_c.values())):,}, "
          f"records assigned differently {sum(1 for r in ids if py_c[r] != sk_c.get(r)):,} -> "
          f"{'IDENTICAL' if clusters_ok else 'DIFFER'}")

    py_m = cluster_precision_recall(truth, pd.Series([py_clusters[r] for r in ids]))
    sk_m = cluster_precision_recall(truth, pd.Series([out["cluster_map"][r] for r in ids]))
    for label, m in (("python", py_m), ("spark", sk_m)):
        print(f"{label}: precision {m['precision'] * 100:.2f}%  recall {m['recall'] * 100:.2f}%  "
              f"(tp {m['true_positive_pairs']:,}, fp {m['false_positive_pairs']:,}, fn {m['false_negative_pairs']:,})")

    ok = pairs_ok and scores_ok and clusters_ok and py_m == sk_m
    print(f"\nPARITY: {'PASS' if ok else 'FAIL'}")
    print(f"total wall time: {time.perf_counter() - t0:.2f}s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
