"""Reference oracle for person matching: exhaustive O(n^2) scoring over a
small sample, the identical role erdq/oracle.py plays for facilities. Never
run over the full 200,000-record person set; that cost is exactly what
erdq/person_matching.py's blocking exists to avoid.
"""

from __future__ import annotations

import itertools

import pandas as pd

from erdq.person_matching import MATCH_THRESHOLD, score_pair


def exhaustive_match_pairs(
    records_df: pd.DataFrame, threshold: float = MATCH_THRESHOLD
) -> set[tuple[str, str]]:
    records = records_df.set_index("record_id").to_dict("index")
    ids = sorted(records.keys())
    matches = set()
    for a, b in itertools.combinations(ids, 2):
        if score_pair(records[a], records[b]) >= threshold:
            matches.add((a, b))
    return matches
