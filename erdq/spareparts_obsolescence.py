"""Obsolete-material detection over resolved spare-parts clusters.

A material is an obsolete-candidate when every equipment unit that uses it
(per the equipment-BOM source, the only source that carries a
parent_equipment_id) has been decommissioned. This runs after clustering,
not per raw record: a material's BOM linkage can be split across several
equipment-BOM rows that only blocking-and-matching brings back together
(the same reason facility-side publish.py and held_resolution.py both
operate on resolved clusters, not raw rows).

The equipment decommission lookup is built directly from the same
equipment registry erdq.spareparts.generate_equipment_registry produced,
not a hand-maintained copy of it, the identical anti-drift discipline
erdq.gates builds its city/state reference table from erdq.reference
directly (see that module's design deep-dive in the README).
"""

from __future__ import annotations

import pandas as pd


def detect_obsolete_candidates(records_with_clusters: pd.DataFrame, equipment: pd.DataFrame) -> dict[str, bool]:
    """Returns predicted_cluster_id -> True for every cluster flagged
    obsolete. Clusters with no equipment-BOM evidence at all are absent
    from the returned dict (nothing to flag them on), not flagged False;
    callers that need an explicit answer for every cluster should treat
    "absent" and "False" the same way, but the distinction matters for
    reporting what fraction of clusters even have linkage data to judge.
    """
    decommissioned = dict(zip(equipment["equipment_id"], equipment["decommissioned"]))
    bom_rows = records_with_clusters[records_with_clusters["source_system"] == "equipment_bom"]
    result: dict[str, bool] = {}
    for cluster_id, group in bom_rows.groupby("predicted_cluster"):
        parent_ids = {p for p in group["parent_equipment_id"] if p}
        if not parent_ids:
            continue
        result[cluster_id] = all(decommissioned.get(p, False) for p in parent_ids)
    return result
