"""Inventory-accuracy and duplicate-catch-rate measurement for the
spare-parts material profile.

"Inventory accuracy" here is a concrete, strict per-material metric: a
true material counts as correctly resolved only if every one of its
member records across the three sources lands in exactly one predicted
cluster, and that cluster contains no other material's records (a true
material split across two predicted clusters, or two true materials
merged into one, both count as wrong). This is deliberately stricter than
the facility/person sides' pairwise precision/recall, which gives
partial credit to a cluster that gets most, but not all, of a material's
records right; inventory accuracy asks "would a planner looking at this
one resolved record trust it completely," a whole-record question, not a
pairwise one.
"""

from __future__ import annotations

import pandas as pd


def exact_recovery_rate(records_df: pd.DataFrame, cluster_col: str) -> float:
    true_groups = records_df.groupby("material_id")["record_id"].apply(frozenset).to_dict()
    pred_membership = records_df.set_index("record_id")[cluster_col].to_dict()
    pred_groups = records_df.groupby(cluster_col)["record_id"].apply(frozenset).to_dict()

    correct = 0
    for true_members in true_groups.values():
        pred_ids = {pred_membership[r] for r in true_members}
        if len(pred_ids) != 1:
            continue
        if pred_groups[next(iter(pred_ids))] == true_members:
            correct += 1
    return correct / len(true_groups)


def naive_exact_match_cluster_ids(records_df: pd.DataFrame) -> pd.Series:
    """The 'before' baseline: group records only by exact
    (manufacturer-code, raw mfr_part_number string) equality, with no
    cross-convention normalization and no fuzzy logic at all, which is
    what a plant has before investing in a reconciliation pipeline. Uses
    the raw mfr_part_number string as typed, not even the extracted digit
    core, since a naive exact-match report is exactly the thing that
    treats "SEW-04821-A3", "SEW 04821", "sew04821a3", and "04821-A3/SEW"
    as four unrelated part numbers.
    """
    return (
        records_df["manufacturer"].fillna("").astype(str)
        + "||"
        + records_df["mfr_part_number"].astype(str)
    )


def seeded_duplicate_catch_rate(
    seeded_pairs: list[tuple[str, str]], cluster_map: dict[str, str]
) -> tuple[int, int]:
    caught = sum(1 for a, b in seeded_pairs if cluster_map.get(a) == cluster_map.get(b))
    return caught, len(seeded_pairs)
