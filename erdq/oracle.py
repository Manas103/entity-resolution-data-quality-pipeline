"""Reference oracle: exhaustive O(n^2) matching over a small sample.

Used only in tests, to prove the blocked pipeline (blocking.py + matcher.py)
does not silently drop true matches that similarity scoring alone would
have found. This is never run over the full 200,000-record set; that
cost is exactly what blocking exists to avoid.
"""

from __future__ import annotations

import itertools

import pandas as pd

from erdq.similarity import MATCH_THRESHOLD, score_pair


def exhaustive_match_pairs(
    records_df: pd.DataFrame, threshold: float = MATCH_THRESHOLD
) -> set[tuple[str, str]]:
    """All (record_id_a, record_id_b) pairs scoring >= threshold, checked pairwise, no blocking."""
    records = records_df.set_index("record_id").to_dict("index")
    ids = sorted(records.keys())
    matches = set()
    for a, b in itertools.combinations(ids, 2):
        if score_pair(records[a], records[b]) >= threshold:
            matches.add((a, b))
    return matches
