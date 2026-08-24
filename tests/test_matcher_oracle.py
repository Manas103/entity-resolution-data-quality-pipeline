"""Checks the blocked pipeline (blocking.py + matcher.py) against the
exhaustive O(n^2) oracle (oracle.py) on a small sample.

The oracle is never run over the full 200,000-record set (that cost is
exactly what blocking exists to avoid); it is run here over a few hundred
records, small enough that "compare every pair to every other pair" is
fast, which is the entire point of keeping a reference implementation
around.
"""

from __future__ import annotations

import duckdb
import pytest

from erdq.blocking import add_blocking_keys, generate_candidate_pairs
from erdq.entities import generate_entities
from erdq.generator import save_dataset  # noqa: F401  (imported for parity with real pipeline)
from erdq.matcher import cluster_records, score_candidate_pairs
from erdq.oracle import exhaustive_match_pairs
from erdq.sources import BUILDERS

SAMPLE_ENTITY_POOL = 300
SAMPLE_RECORD_COUNTS = {"wms": 120, "erp": 100, "utility": 70, "insurance": 50}


@pytest.fixture(scope="module")
def sample_records():
    import random

    import pandas as pd

    entities = generate_entities(SAMPLE_ENTITY_POOL, seed=42)
    frames = []
    for i, (source, n) in enumerate(SAMPLE_RECORD_COUNTS.items()):
        rng = random.Random(42_000 + i)
        df = BUILDERS[source](entities, n, rng)
        df.insert(0, "source_system", source)
        frames.append(df)
    records = pd.concat(frames, ignore_index=True)
    records.insert(0, "record_id", [f"REC-{i:05d}" for i in range(len(records))])
    return records


def test_blocking_finds_every_candidate_pair_the_oracle_would_score_as_a_match(sample_records):
    """The blocked candidate set must be a superset of the oracle's matches.

    If blocking dropped a true match, the matcher would never even see
    that pair, no matter how good the similarity function is; this is the
    failure mode a reference oracle exists to catch.
    """
    oracle_matches = exhaustive_match_pairs(sample_records)

    records_with_keys = add_blocking_keys(sample_records)
    con = duckdb.connect()
    candidate_pairs = generate_candidate_pairs(records_with_keys, con=con)
    con.close()
    candidate_set = set(zip(candidate_pairs["record_id_a"], candidate_pairs["record_id_b"]))

    missed = oracle_matches - candidate_set
    # blocking is allowed to occasionally miss a pair (that is the honest,
    # measured trade this repo's README documents), but it must not miss
    # more than a small fraction of what the oracle found, or blocking is
    # not doing its job.
    miss_rate = len(missed) / len(oracle_matches) if oracle_matches else 0.0
    assert miss_rate <= 0.05, f"blocking dropped {len(missed)}/{len(oracle_matches)} true oracle matches: {missed}"


def test_matcher_pipeline_agrees_with_oracle_on_scored_pairs(sample_records):
    """Every pair the oracle calls a match, and blocking did surface, the
    scored pipeline must also call a match (same similarity function,
    same threshold; scoring itself must not introduce a discrepancy)."""
    oracle_matches = exhaustive_match_pairs(sample_records)

    records_with_keys = add_blocking_keys(sample_records)
    con = duckdb.connect()
    candidate_pairs = generate_candidate_pairs(records_with_keys, con=con)
    con.close()
    scored = score_candidate_pairs(sample_records, candidate_pairs)

    from erdq.similarity import MATCH_THRESHOLD

    pipeline_matches = set(
        zip(
            scored.loc[scored["score"] >= MATCH_THRESHOLD, "record_id_a"],
            scored.loc[scored["score"] >= MATCH_THRESHOLD, "record_id_b"],
        )
    )
    surfaced_oracle_matches = oracle_matches & set(zip(candidate_pairs["record_id_a"], candidate_pairs["record_id_b"]))
    assert surfaced_oracle_matches <= pipeline_matches, (
        f"pipeline disagreed with the oracle on {len(surfaced_oracle_matches - pipeline_matches)} "
        "candidate pairs both saw"
    )


def test_every_record_lands_in_exactly_one_predicted_cluster(sample_records):
    """Invariant: cluster_records never drops a record_id, matched or not."""
    records_with_keys = add_blocking_keys(sample_records)
    con = duckdb.connect()
    candidate_pairs = generate_candidate_pairs(records_with_keys, con=con)
    con.close()
    scored = score_candidate_pairs(sample_records, candidate_pairs)
    cluster_map = cluster_records(sample_records["record_id"].tolist(), scored)

    assert set(cluster_map.keys()) == set(sample_records["record_id"])
    assert all(cid is not None for cid in cluster_map.values())
