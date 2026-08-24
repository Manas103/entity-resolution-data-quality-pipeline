"""Sanity checks on the dataset generator and the pairwise evaluator,
independent of the matching pipeline itself: the ground truth the matcher
is scored against has to be correct before that score means anything."""

from __future__ import annotations

import random

import pandas as pd

from erdq import reference as ref
from erdq.entities import generate_entities
from erdq.evaluate import precision_recall, predicted_pairs, true_pairs
from erdq.sources import BUILDERS


def test_generate_entities_produces_distinct_ids():
    entities = generate_entities(200, seed=1)
    assert len(entities) == 200
    assert entities["entity_id"].nunique() == 200


def test_generate_entities_is_deterministic_given_a_seed():
    a = generate_entities(50, seed=7)
    b = generate_entities(50, seed=7)
    pd.testing.assert_frame_equal(a, b)


def test_source_builders_only_reference_real_entity_ids():
    entities = generate_entities(100, seed=3)
    for i, (source, builder) in enumerate(BUILDERS.items()):
        rng = random.Random(1000 + i)
        df = builder(entities, 40, rng)
        assert set(df["entity_id"]) <= set(entities["entity_id"])
        assert len(df) == 40


def test_true_pairs_matches_manual_expectation():
    records = pd.DataFrame(
        {
            "record_id": ["R1", "R2", "R3", "R4"],
            "entity_id": ["E1", "E1", "E1", "E2"],
        }
    )
    pairs = true_pairs(records)
    assert pairs == {("R1", "R2"), ("R1", "R3"), ("R2", "R3")}


def test_predicted_pairs_ignores_singleton_clusters():
    cluster_map = {"R1": "C1", "R2": "C1", "R3": "C2"}
    pairs = predicted_pairs(cluster_map)
    assert pairs == {("R1", "R2")}


def test_precision_recall_perfect_match():
    pairs = {("R1", "R2"), ("R2", "R3")}
    metrics = precision_recall(pairs, pairs)
    assert metrics["precision"] == 1.0
    assert metrics["recall"] == 1.0
    assert metrics["false_positive_pairs"] == 0
    assert metrics["false_negative_pairs"] == 0


def test_precision_recall_no_predictions_gives_zero_recall_full_precision():
    truth = {("R1", "R2")}
    metrics = precision_recall(truth, set())
    assert metrics["recall"] == 0.0
    assert metrics["precision"] == 1.0  # vacuously: nothing predicted, nothing wrong


def test_precision_recall_all_false_positives():
    truth = set()
    predicted = {("R1", "R2")}
    metrics = precision_recall(truth, predicted)
    assert metrics["precision"] == 0.0
    assert metrics["recall"] == 1.0  # vacuously: nothing to find, nothing missed


def test_source_record_counts_sum_to_200000():
    assert sum(ref.SOURCE_RECORD_COUNTS.values()) == 200_000
