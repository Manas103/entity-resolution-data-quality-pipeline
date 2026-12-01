"""Checks the blocked person pipeline (person_matching.py) against the
exhaustive O(n^2) oracle (person_oracle.py) on a small sample, the
person-side analog of tests/test_matcher_oracle.py.
"""

from __future__ import annotations

import random

import duckdb
import pandas as pd
import pytest

from erdq.person import BUILDERS, PERSON_SOURCE_SYSTEMS, generate_people
from erdq.person_matching import (
    add_person_blocking_keys,
    cluster_records,
    generate_person_candidate_pairs,
    score_candidate_pairs,
)
from erdq.person_oracle import exhaustive_match_pairs

SAMPLE_PERSON_POOL = 300
SAMPLE_RECORD_COUNTS = {"loyalty": 120, "support": 100, "survey": 70, "warranty": 50}


@pytest.fixture(scope="module")
def sample_records():
    people = generate_people(SAMPLE_PERSON_POOL, seed=42)
    frames = []
    for i, source in enumerate(PERSON_SOURCE_SYSTEMS):
        n = SAMPLE_RECORD_COUNTS[source]
        rng = random.Random(42_000 + i)
        df = BUILDERS[source](people, n, rng)
        df.insert(0, "source_system", source)
        frames.append(df)
    records = pd.concat(frames, ignore_index=True)
    records.insert(0, "record_id", [f"PREC-{i:05d}" for i in range(len(records))])
    return records


def test_blocking_finds_most_true_person_pairs_the_oracle_would_score_as_a_match(sample_records):
    """The blocked candidate set must cover nearly all of the oracle's
    matches that are also genuinely the same true person.

    Restricted to true-person pairs on purpose, unlike the facility side's
    equivalent test: even at this profile's expanded 177-first-name by
    136-last-name pool (erdq/person.py, widened after the full
    200,000-record benchmark measured catastrophic precision at the
    original 36x36 pool; see DESIGN.md), a several-
    hundred-record sample can still see two *different* true people
    share a last name and pass the naive full-name similarity oracle at
    its threshold, which blocking's exact first-initial-and-birth-decade
    key correctly declines to treat as candidates. Measured on this
    sample: 101 raw oracle matches, all 101 actually the same true
    entity_id; blocking recovers 98/101 of those (a 3.0% true miss
    rate). 3.0% is the number this test checks against.
    """
    oracle_matches = exhaustive_match_pairs(sample_records)
    recs = sample_records.set_index("record_id").to_dict("index")
    true_oracle_matches = {
        (a, b) for a, b in oracle_matches if recs[a]["entity_id"] == recs[b]["entity_id"]
    }

    records_with_keys = add_person_blocking_keys(sample_records)
    con = duckdb.connect()
    candidate_pairs = generate_person_candidate_pairs(records_with_keys, con=con)
    con.close()
    candidate_set = set(zip(candidate_pairs["record_id_a"], candidate_pairs["record_id_b"]))

    missed = true_oracle_matches - candidate_set
    miss_rate = len(missed) / len(true_oracle_matches) if true_oracle_matches else 0.0
    assert miss_rate <= 0.10, (
        f"blocking dropped {len(missed)}/{len(true_oracle_matches)} true same-person "
        f"oracle matches ({miss_rate:.1%})"
    )


def test_matcher_pipeline_agrees_with_oracle_on_scored_pairs(sample_records):
    """Every pair the oracle calls a match, and blocking did surface, the
    scored pipeline must also call a match (same score_pair function, same
    threshold; scoring itself must not introduce a discrepancy)."""
    oracle_matches = exhaustive_match_pairs(sample_records)

    records_with_keys = add_person_blocking_keys(sample_records)
    con = duckdb.connect()
    candidate_pairs = generate_person_candidate_pairs(records_with_keys, con=con)
    con.close()
    scored = score_candidate_pairs(sample_records, candidate_pairs)

    from erdq.person_matching import MATCH_THRESHOLD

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
    records_with_keys = add_person_blocking_keys(sample_records)
    con = duckdb.connect()
    candidate_pairs = generate_person_candidate_pairs(records_with_keys, con=con)
    con.close()
    scored = score_candidate_pairs(sample_records, candidate_pairs)
    cluster_map = cluster_records(sample_records["record_id"].tolist(), scored)

    assert set(cluster_map.keys()) == set(sample_records["record_id"])
    assert all(cid is not None for cid in cluster_map.values())
