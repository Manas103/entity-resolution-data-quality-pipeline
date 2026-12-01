"""Differential test: the PySpark path must produce exactly what the Python
path produces on the same input.

Compared stage by stage, so a disagreement points at the stage that caused
it: blocking keys per record, the candidate-pair set, the score of every
candidate pair (exact float equality, both paths call the same scorer),
and the final clustering (as partitions, canonicalized to the smallest
member record_id, because union-find roots are arbitrary).

Skipped when pyspark or a Java runtime is not available, so the core suite
still runs without Spark. CI installs both and runs this file in its own job.
"""

from __future__ import annotations

import os
import shutil

import pandas as pd
import pytest

pytest.importorskip("pyspark")
if not (shutil.which("java") or os.environ.get("JAVA_HOME")):
    pytest.skip("no Java runtime for Spark", allow_module_level=True)

from erdq import spark_pipeline as sp
from erdq.blocking import add_blocking_keys, generate_candidate_pairs
from erdq.evaluate import cluster_precision_recall
from erdq.generator import generate_sample_dataset
from erdq.matcher import cluster_records, score_candidate_pairs

N_ENTITIES = 1_500  # 6,000 records across the four sources


@pytest.fixture(scope="module")
def spark():
    session = sp.get_spark("erdq-tests", master="local[2]", driver_memory="1g", shuffle_partitions=4)
    yield session
    session.stop()


@pytest.fixture(scope="module")
def records():
    _, recs = generate_sample_dataset(N_ENTITIES, seed=20260401)
    return recs


@pytest.fixture(scope="module")
def python_path(records):
    keyed = add_blocking_keys(records)
    pairs = generate_candidate_pairs(keyed)
    scored = score_candidate_pairs(records, pairs)
    clusters = cluster_records(records["record_id"].tolist(), scored)
    return {"keyed": keyed, "pairs": pairs, "scored": scored, "clusters": clusters}


@pytest.fixture(scope="module")
def spark_path(spark, records):
    out = sp.resolve(spark, records)
    out["keyed_pdf"] = out["keyed"].select(
        "record_id", "_street_number", "_street_name", "_street_type", "_zip3"
    ).toPandas()
    out["pairs_pdf"] = out["pairs"].toPandas()
    out["scored_pdf"] = out["scored"].toPandas()
    return out


def test_blocking_keys_match_per_record(python_path, spark_path):
    cols = ["record_id", "_street_number", "_street_name", "_street_type", "_zip3"]
    py = python_path["keyed"][cols].sort_values("record_id").reset_index(drop=True)
    sk = spark_path["keyed_pdf"][cols].sort_values("record_id").reset_index(drop=True)
    pd.testing.assert_frame_equal(py.astype(str), sk.astype(str))


def test_blocking_keys_match_on_malformed_addresses(spark):
    addresses = [
        "", "  ", "Main", "12 Main", "12  Main   St.", "  9 Old Mill Rd..  ", "77 Harbor Xyz",
        "100 Falcon Pkwy.", "5 A B C Blvd", None,
    ]
    rows = pd.DataFrame({
        "record_id": [f"R{i}" for i in range(len(addresses))],
        "source_system": "wms", "facility_name": "x", "street_address": addresses,
        "city": "Erie", "state": "PA", "zip5": ["", None, "1", "12", "123", "12345", "", "99999", "4", "55555"],
        "storage_capacity": 1.0, "max_payload": 1.0,
    })
    cols = ["record_id", "_street_number", "_street_name", "_street_type", "_zip3"]
    py = add_blocking_keys(rows)[cols].astype(str)
    sk = sp.add_blocking_keys(sp.records_to_spark(spark, rows)).select(*cols).toPandas().astype(str)
    sk = sk.sort_values("record_id").reset_index(drop=True)
    py = py.sort_values("record_id").reset_index(drop=True)
    pd.testing.assert_frame_equal(py, sk)


def test_candidate_pair_sets_are_identical(python_path, spark_path):
    py = set(zip(python_path["pairs"]["record_id_a"], python_path["pairs"]["record_id_b"]))
    sk = set(zip(spark_path["pairs_pdf"]["record_id_a"], spark_path["pairs_pdf"]["record_id_b"]))
    assert len(py) > 10_000
    assert sk == py
    assert spark_path["n_candidate_pairs"] == len(py)


def test_every_pair_scores_identically(python_path, spark_path):
    py = python_path["scored"].set_index(["record_id_a", "record_id_b"])["score"]
    sk = spark_path["scored_pdf"].set_index(["record_id_a", "record_id_b"])["score"]
    assert len(sk) == len(py)
    diff = (py.sort_index() - sk.sort_index()).abs()
    assert diff.max() == 0.0


def test_clusters_are_identical_partitions(records, python_path, spark_path):
    py = sp.canonical_clusters(python_path["clusters"])
    sk = sp.canonical_clusters(spark_path["cluster_map"])
    assert set(sk) == set(records["record_id"])
    assert sk == py
    # the Spark label is already the smallest member id, so canonicalizing is a no-op
    assert sk == spark_path["cluster_map"]


def test_precision_recall_identical(records, python_path, spark_path):
    ids = records["record_id"].tolist()
    truth = records.set_index("record_id")["entity_id"].loc[ids]
    py = cluster_precision_recall(truth, pd.Series([python_path["clusters"][r] for r in ids]))
    sk = cluster_precision_recall(truth, pd.Series([spark_path["cluster_map"][r] for r in ids]))
    assert py == sk
    assert py["precision"] > 0.99 and py["recall"] > 0.99


def test_connected_components_on_a_chain(spark):
    """A path graph needs one round per hop; the label must still reach the far end."""
    ids = [f"N{i:03d}" for i in range(12)]
    vertices = spark.createDataFrame([(i,) for i in ids], "record_id string")
    edges = spark.createDataFrame([(ids[i], ids[i + 1]) for i in range(len(ids) - 1)] + [("N000", "N000")],
                                  "record_id_a string, record_id_b string")
    clusters, rounds = sp.connected_components(spark, vertices, edges)
    labels = dict(clusters.toPandas().values.tolist())
    assert set(labels.values()) == {"N000"}
    assert rounds >= 11


def test_missing_text_fields_score_identically(spark):
    """Blank text arrives as NaN on the Python side (pandas 3, parquet) and
    as null on the Spark side; both paths must treat it as missing."""
    nan = float("nan")
    rows = pd.DataFrame({
        "record_id": [f"M{i}" for i in range(6)],
        "source_system": ["wms", "erp", "utility", "insurance", "wms", "utility"],
        "facility_name": ["Harbor Logistics Hub", nan, "Erie DC #2", None, "Harbor Hub", ""],
        "street_address": ["120 Harbor Rd", "120 Harb0r Road", nan, "120 Harbor Rd", "120 Harbor Rd.", "12 X"],
        "city": ["Erie", nan, "Erie", "Erie", None, "Erie"],
        "state": ["PA"] * 6,
        "zip5": ["16501", "16501", nan, "16501", "", "16502"],
        "storage_capacity": [40_000.0, 3_716.0, nan, 40_100.0, 39_000.0, 41_000.0],
        "max_payload": [500_000.0, 226_796.0, 500_000.0, nan, 505_000.0, 499_000.0],
        "entity_id": ["E1"] * 6,
    })
    py_pairs = generate_candidate_pairs(add_blocking_keys(rows))
    py = score_candidate_pairs(rows, py_pairs).set_index(["record_id_a", "record_id_b"])["score"].sort_index()
    out = sp.resolve(spark, rows)
    sk = out["scored"].toPandas().set_index(["record_id_a", "record_id_b"])["score"].sort_index()
    assert len(py) >= 8
    pd.testing.assert_series_equal(py, sk, check_exact=True)
