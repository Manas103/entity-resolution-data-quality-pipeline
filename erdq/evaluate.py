"""Pairwise precision/recall of resolved clusters against the seeded ground truth.

Pairwise evaluation (every within-cluster pair counted, not whole-cluster
exact match) is the standard entity-resolution metric: it partially
credits a cluster that got most, but not all, of an entity's records
right, rather than treating any imperfect cluster as a total miss.
"""

from __future__ import annotations

import itertools
from collections import defaultdict

import pandas as pd


def true_pairs(records_df: pd.DataFrame) -> set[tuple[str, str]]:
    """Every pair of record_ids that truly share an entity_id."""
    pairs: set[tuple[str, str]] = set()
    for _, group in records_df.groupby("entity_id"):
        ids = sorted(group["record_id"].tolist())
        for a, b in itertools.combinations(ids, 2):
            pairs.add((a, b))
    return pairs


def predicted_pairs(cluster_map: dict[str, str]) -> set[tuple[str, str]]:
    """Every pair of record_ids the pipeline placed in the same predicted cluster."""
    clusters: dict[str, list[str]] = defaultdict(list)
    for rid, cid in cluster_map.items():
        clusters[cid].append(rid)
    pairs: set[tuple[str, str]] = set()
    for members in clusters.values():
        if len(members) < 2:
            continue
        for a, b in itertools.combinations(sorted(members), 2):
            pairs.add((a, b))
    return pairs


def precision_recall(
    true: set[tuple[str, str]], predicted: set[tuple[str, str]]
) -> dict:
    tp = len(true & predicted)
    fp = len(predicted - true)
    fn = len(true - predicted)
    precision = tp / len(predicted) if predicted else 1.0
    recall = tp / len(true) if true else 1.0
    return {
        "true_positive_pairs": tp,
        "false_positive_pairs": fp,
        "false_negative_pairs": fn,
        "true_pair_count": len(true),
        "predicted_pair_count": len(predicted),
        "precision": precision,
        "recall": recall,
    }
