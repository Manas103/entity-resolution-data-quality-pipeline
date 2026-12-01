"""Scores candidate pairs and clusters matched records into resolved entities."""

from __future__ import annotations

import pandas as pd

from erdq.similarity import MATCH_THRESHOLD, score_pair


class UnionFind:
    def __init__(self, ids: list[str]):
        self.parent = {i: i for i in ids}
        self.rank = {i: 0 for i in ids}

    def find(self, x: str) -> str:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


def score_candidate_pairs(
    records_df: pd.DataFrame, candidate_pairs: pd.DataFrame
) -> pd.DataFrame:
    """Computes a match score for every candidate pair. Returns pairs with a 'score' column."""
    records = records_df.set_index("record_id").to_dict("index")
    scores = [
        score_pair(records[a], records[b])
        for a, b in zip(candidate_pairs["record_id_a"], candidate_pairs["record_id_b"])
    ]
    out = candidate_pairs.copy()
    out["score"] = scores
    return out


def cluster_records(
    record_ids: list[str], scored_pairs: pd.DataFrame, threshold: float = MATCH_THRESHOLD
) -> dict[str, str]:
    """Union-find over pairs scoring >= threshold. Returns record_id -> predicted_cluster_id.

    Every record_id gets a cluster, including ones with no matching
    candidate pair at all (their own singleton cluster), so no record
    silently drops out of the resolved-entity output.
    """
    uf = UnionFind(record_ids)
    matched = scored_pairs[scored_pairs["score"] >= threshold]
    for a, b in zip(matched["record_id_a"], matched["record_id_b"]):
        uf.union(a, b)
    return {rid: uf.find(rid) for rid in record_ids}


def canonical_clusters(cluster_map: dict) -> dict:
    """Relabels any record_id -> cluster mapping to record_id -> smallest
    member record_id, so two clusterings can be compared for equality."""
    smallest: dict = {}
    for rid, cid in cluster_map.items():
        cur = smallest.get(cid)
        if cur is None or rid < cur:
            smallest[cid] = rid
    return {rid: smallest[cid] for rid, cid in cluster_map.items()}
