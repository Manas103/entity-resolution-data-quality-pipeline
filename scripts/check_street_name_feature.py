#!/usr/bin/env python
"""Measures the street-name feature bug and its fix on the full 200,000 records.

    python scripts/check_street_name_feature.py

Before the fix, similarity.compute_features read a `_street_name` key that
only blocking.add_blocking_keys adds, while every facility caller scored the
original (unkeyed) records. Both sides were therefore "" and
fuzz.ratio("", "") is 100, so the 0.20-weight street-name feature was the
constant 100 for every candidate pair. This script scores every candidate
pair once, then evaluates two variants from the same feature vectors:

  constant_100  street-name sub-score forced to 100 (the old behavior)
  parsed        street-name sub-score computed from each record's address

and prints the sub-score distribution plus precision/recall for both, at
the unchanged 72.0 threshold.
"""

from __future__ import annotations

import dataclasses
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb
import pandas as pd

from erdq.blocking import add_blocking_keys, generate_candidate_pairs
from erdq.evaluate import cluster_precision_recall
from erdq.generator import generate_dataset
from erdq.matcher import cluster_records
from erdq.similarity import MATCH_THRESHOLD, compute_features, score_from_features

SEED = 20260401


def main() -> None:
    t0 = time.perf_counter()
    _, records = generate_dataset(seed=SEED)
    con = duckdb.connect()
    pairs = generate_candidate_pairs(add_blocking_keys(records), con=con)
    con.close()
    by_id = records.set_index("record_id").to_dict("index")
    entity_of = {rid: r["entity_id"] for rid, r in by_id.items()}

    old_scores, new_scores, street_scores = [], [], []
    same_entity = []
    for a, b in zip(pairs["record_id_a"], pairs["record_id_b"]):
        f = compute_features(by_id[a], by_id[b])
        street_scores.append(f.street_name_score)
        new_scores.append(score_from_features(f))
        old_scores.append(score_from_features(dataclasses.replace(f, street_name_score=100.0)))
        same_entity.append(entity_of[a] == entity_of[b])

    s = pd.Series(street_scores)
    same = pd.Series(same_entity)
    print(f"candidate pairs: {len(pairs):,}")
    print(f"street-name sub-score == 100 on parsed addresses: {(s == 100).sum():,} of {len(s):,} "
          f"({100 * (s == 100).mean():.2f}%)")
    print(f"  true-match pairs with street score 100:     {((s == 100) & same).sum():,} of {same.sum():,}")
    print(f"  non-match pairs with street score 100:      {((s == 100) & ~same).sum():,} of {(~same).sum():,}")
    print("old behavior: street-name sub-score == 100 on every pair (constant)")

    ids = records["record_id"].tolist()
    truth = records.set_index("record_id")["entity_id"]
    for label, scores in (("constant_100", old_scores), ("parsed", new_scores)):
        scored = pairs.copy()
        scored["score"] = scores
        cmap = cluster_records(ids, scored, threshold=MATCH_THRESHOLD)
        pred = pd.Series([cmap[r] for r in ids], index=ids)
        m = cluster_precision_recall(truth.loc[ids], pred)
        matched = int((scored["score"] >= MATCH_THRESHOLD).sum())
        print(f"\n[{label}] threshold {MATCH_THRESHOLD}")
        print(f"  pairs at or above threshold: {matched:,}")
        print(f"  predicted clusters:          {pred.nunique():,}")
        print(f"  true positive pairs:         {m['true_positive_pairs']:,}")
        print(f"  false positive pairs:        {m['false_positive_pairs']:,}")
        print(f"  false negative pairs:        {m['false_negative_pairs']:,}")
        print(f"  PRECISION: {m['precision'] * 100:.2f}%")
        print(f"  RECALL:    {m['recall'] * 100:.2f}%")
    print(f"\ntotal wall time: {time.perf_counter() - t0:.2f}s")


if __name__ == "__main__":
    main()
