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


def cluster_precision_recall(true_ids: pd.Series, pred_ids: pd.Series) -> dict:
    """Pairwise precision/recall computed from a contingency table instead
    of materialized pair sets.

    true_pairs()/predicted_pairs() above build every pair explicitly, which
    is fine at the facility side's cluster sizes but breaks (MemoryError)
    the moment a clustering produces even one cluster in the tens of
    thousands, which the offender-resolution extension's Findings entry
    documents happening in practice on this synthetic dataset's small name
    pool. The counting identity avoids ever forming a pair: for two
    clusterings of the same n items, the number of pairs placed together by
    both equals the sum, over every (true_cluster, predicted_cluster)
    intersection, of C(|intersection|, 2). That sum is computed by grouping
    records by (true_id, pred_id) and summing a closed-form combination
    count per group, which is O(n) rather than O(n^2) regardless of how
    large any single cluster is.
    """

    def comb2(n: int) -> int:
        return n * (n - 1) // 2

    df = pd.DataFrame({"true_id": true_ids.to_numpy(), "pred_id": pred_ids.to_numpy()})
    tp = int(df.groupby(["true_id", "pred_id"]).size().map(comb2).sum())
    true_pair_count = int(df.groupby("true_id").size().map(comb2).sum())
    predicted_pair_count = int(df.groupby("pred_id").size().map(comb2).sum())
    fp = predicted_pair_count - tp
    fn = true_pair_count - tp
    precision = tp / predicted_pair_count if predicted_pair_count else 1.0
    recall = tp / true_pair_count if true_pair_count else 1.0
    return {
        "true_positive_pairs": tp,
        "false_positive_pairs": fp,
        "false_negative_pairs": fn,
        "true_pair_count": true_pair_count,
        "predicted_pair_count": predicted_pair_count,
        "precision": precision,
        "recall": recall,
    }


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
