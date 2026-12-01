"""PySpark execution path for the facility entity-resolution pipeline.

Same three stages as the Python path (blocking.py, similarity.py,
matcher.py), expressed as Spark DataFrame work so the pipeline can run on
a cluster instead of one Python process:

1. Blocking keys are derived with native Spark SQL functions (no Python
   UDF): the street number and street name come from splitting the
   address on whitespace, the street type through a literal map built from
   the same lookup table normalize.parse_address uses, and zip3 from a
   substring. The two blocking passes (state + zip3, state + street number)
   are two equi-joins with a `record_id_a < record_id_b` filter, unioned
   and de-duplicated, exactly the DuckDB query in blocking.py.
2. Scoring runs the existing scorer, erdq.similarity.score_pair, inside
   Spark's Python workers through `mapInPandas` (Arrow batches). The
   scorer is rapidfuzz-based rule code; re-implementing token_sort_ratio
   in Spark SQL would be a second scorer to keep in sync, and Spark's
   built-in levenshtein is a different metric. Sharing one scorer means
   the two paths can only disagree in blocking or clustering, which is
   what the differential test checks.
3. Clustering is connected components over the matched edges, computed
   with iterative min-label propagation: every record starts labeled with
   its own record_id, each round every record takes the smallest label
   among itself and its neighbors, and the loop stops when no label
   changes. The final label is the smallest record_id in the component.
   The Python path's union-find picks arbitrary roots, so comparisons
   canonicalize both sides to "smallest member record_id".

Local mode only in this repository (`local[4]`, driver memory 4g by
default): the measured runs are on a shared desktop, not a cluster.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

import pandas as pd

from erdq.normalize import _STREET_TYPE_LOOKUP
from erdq.matcher import canonical_clusters  # noqa: F401  (re-exported)
from erdq.similarity import MATCH_THRESHOLD, score_pair

# the raw columns the scorer reads; anything else is not shipped to workers
SCORE_COLUMNS = [
    "record_id", "source_system", "facility_name", "street_address",
    "city", "state", "zip5", "storage_capacity", "max_payload",
]

DEFAULT_MASTER = "local[4]"
DEFAULT_DRIVER_MEMORY = "4g"
DEFAULT_SHUFFLE_PARTITIONS = 8


def get_spark(
    app_name: str = "erdq",
    master: str = DEFAULT_MASTER,
    driver_memory: str = DEFAULT_DRIVER_MEMORY,
    shuffle_partitions: int = DEFAULT_SHUFFLE_PARTITIONS,
):
    from pyspark.sql import SparkSession

    # Python workers must run the same interpreter (same rapidfuzz/jellyfish)
    # and be able to import erdq, whatever directory the driver started in.
    logging.getLogger("py4j").setLevel(logging.WARNING)
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)
    repo_root = str(Path(__file__).resolve().parent.parent)
    paths = os.environ.get("PYTHONPATH", "").split(os.pathsep)
    if repo_root not in paths:
        os.environ["PYTHONPATH"] = os.pathsep.join([repo_root] + [p for p in paths if p])

    return (
        SparkSession.builder.appName(app_name)
        .master(master)
        .config("spark.driver.memory", driver_memory)
        .config("spark.sql.shuffle.partitions", str(shuffle_partitions))
        .config("spark.sql.execution.arrow.pyspark.enabled", "true")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )


def records_to_spark(spark, records: pd.DataFrame):
    """Ships the scorer's columns to Spark with an explicit schema."""
    from pyspark.sql.types import DoubleType, StringType, StructField, StructType

    schema = StructType(
        [StructField(c, DoubleType() if c in ("storage_capacity", "max_payload") else StringType())
         for c in SCORE_COLUMNS]
    )
    pdf = records[SCORE_COLUMNS].copy()
    for c in SCORE_COLUMNS:
        if c in ("storage_capacity", "max_payload"):
            pdf[c] = pdf[c].astype("float64")
        else:
            pdf[c] = pdf[c].astype(object).where(pdf[c].notna(), None)
    return spark.createDataFrame(pdf, schema=schema)


def add_blocking_keys(df):
    """Native-SQL port of blocking.add_blocking_keys / normalize.parse_address.

    parse_address: strip + whitespace split; fewer than 3 tokens gives
    ("", "", ""); otherwise number = first token, name = middle tokens
    joined by one space, type = last token lowercased with trailing dots
    removed, mapped through the street-type lookup or else its first 3
    characters.
    """
    from pyspark.sql import functions as F

    lookup = F.create_map(*[F.lit(x) for kv in sorted(_STREET_TYPE_LOOKUP.items()) for x in kv])
    tokens = F.filter(F.split(F.coalesce(F.col("street_address"), F.lit("")), r"\s+"), lambda t: t != "")
    n = F.size(tokens)
    ok = n >= 3
    type_token = F.regexp_replace(F.lower(F.try_element_at(tokens, F.lit(-1))), r"\.+$", "")
    return (
        df.withColumn("_tokens", tokens)
        .withColumn("_street_number", F.when(ok, F.try_element_at(tokens, F.lit(1))).otherwise(F.lit("")))
        .withColumn(
            "_street_name",
            F.when(ok, F.array_join(F.slice(tokens, 2, n - 2), " ")).otherwise(F.lit("")),
        )
        .withColumn(
            "_street_type",
            F.when(ok, F.coalesce(F.try_element_at(lookup, type_token), F.substring(type_token, 1, 3))).otherwise(F.lit("")),
        )
        .withColumn("_zip3", F.coalesce(F.substring(F.col("zip5"), 1, 3), F.lit("")))
        .drop("_tokens")
    )


def generate_candidate_pairs(keyed):
    """Two equi-join blocking passes, unioned and de-duplicated."""
    from pyspark.sql import functions as F

    k = keyed.select("record_id", "state", "_zip3", "_street_number")
    a, b = k.alias("a"), k.alias("b")
    pass_zip = a.join(
        b,
        (F.col("a.state") == F.col("b.state"))
        & (F.col("a._zip3") == F.col("b._zip3"))
        & (F.col("a._zip3") != "")
        & (F.col("a.record_id") < F.col("b.record_id")),
    ).select(F.col("a.record_id").alias("record_id_a"), F.col("b.record_id").alias("record_id_b"))
    pass_number = a.join(
        b,
        (F.col("a.state") == F.col("b.state"))
        & (F.col("a._street_number") == F.col("b._street_number"))
        & (F.col("a._street_number") != "")
        & (F.col("a.record_id") < F.col("b.record_id")),
    ).select(F.col("a.record_id").alias("record_id_a"), F.col("b.record_id").alias("record_id_b"))
    return pass_zip.union(pass_number).distinct()


def _score_batches(batches):
    fields = [c for c in SCORE_COLUMNS if c != "record_id"]
    for pdf in batches:
        rec_a = pdf[[f"a_{c}" for c in fields]].rename(columns=lambda c: c[2:]).to_dict("records")
        rec_b = pdf[[f"b_{c}" for c in fields]].rename(columns=lambda c: c[2:]).to_dict("records")
        scores = [score_pair(ra, rb) for ra, rb in zip(rec_a, rec_b)]
        yield pd.DataFrame(
            {"record_id_a": pdf["record_id_a"], "record_id_b": pdf["record_id_b"], "score": scores}
        )


def score_candidate_pairs(records_df, pairs):
    """Joins both sides' fields onto each pair and runs score_pair per Arrow batch."""
    from pyspark.sql import functions as F

    fields = [c for c in SCORE_COLUMNS if c != "record_id"]
    ra = records_df.select([F.col("record_id").alias("record_id_a")] + [F.col(c).alias(f"a_{c}") for c in fields])
    rb = records_df.select([F.col("record_id").alias("record_id_b")] + [F.col(c).alias(f"b_{c}") for c in fields])
    joined = pairs.join(ra, "record_id_a").join(rb, "record_id_b")
    joined = joined.select(["record_id_a", "record_id_b"] + [f"a_{c}" for c in fields] + [f"b_{c}" for c in fields])
    return joined.mapInPandas(_score_batches, schema="record_id_a string, record_id_b string, score double")


def connected_components(spark, record_ids, edges, max_iterations: int = 100):
    """Min-label propagation. Returns (DataFrame[record_id, cluster_id], rounds).

    Each round is materialized with an eager localCheckpoint so the query
    plan does not grow with the number of rounds."""
    from pyspark.sql import functions as F

    sym = edges.select(F.col("record_id_a").alias("src"), F.col("record_id_b").alias("dst")).union(
        edges.select(F.col("record_id_b").alias("src"), F.col("record_id_a").alias("dst"))
    ).cache()
    labels = record_ids.select("record_id", F.col("record_id").alias("label")).localCheckpoint()
    rounds = 0
    while True:
        rounds += 1
        if rounds > max_iterations:
            raise RuntimeError(f"connected components did not converge in {max_iterations} rounds")
        neighbor_min = (
            sym.join(labels, sym.src == labels.record_id)
            .groupBy(sym.dst.alias("record_id"))
            .agg(F.min("label").alias("nlabel"))
        )
        new_labels = (
            labels.join(neighbor_min, "record_id", "left")
            .select(
                "record_id",
                F.least(F.col("label"), F.coalesce(F.col("nlabel"), F.col("label"))).alias("label"),
                (F.col("nlabel").isNotNull() & (F.col("nlabel") < F.col("label"))).alias("changed"),
            )
        )
        new_labels = new_labels.localCheckpoint()
        changed = new_labels.filter("changed").count()
        labels = new_labels.select("record_id", "label")
        if changed == 0:
            break
    sym.unpersist()
    return labels.withColumnRenamed("label", "cluster_id"), rounds


def resolve(spark, records: pd.DataFrame, threshold: float = MATCH_THRESHOLD) -> dict:
    """Runs blocking -> scoring -> clustering in Spark.

    Returns pandas results (candidate pairs, scored pairs, cluster map keyed
    by record_id with the smallest-member-record_id cluster label) and
    per-stage wall-clock timings. Each stage is forced with an action so
    its timing is its own.
    """
    timings = {}
    t0 = time.perf_counter()
    sdf = records_to_spark(spark, records).cache()
    sdf.count()
    timings["load"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    keyed = add_blocking_keys(sdf).cache()
    pairs = generate_candidate_pairs(keyed).cache()
    n_pairs = pairs.count()
    timings["blocking"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    scored = score_candidate_pairs(sdf, pairs).cache()
    scored.count()
    timings["scoring"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    edges = scored.filter(scored.score >= threshold).select("record_id_a", "record_id_b")
    clusters, rounds = connected_components(spark, sdf.select("record_id"), edges)
    cluster_pdf = clusters.toPandas()
    timings["clustering"] = time.perf_counter() - t0

    out = {
        "n_candidate_pairs": n_pairs,
        "keyed": keyed,
        "pairs": pairs,
        "scored": scored,
        "cluster_map": dict(zip(cluster_pdf["record_id"], cluster_pdf["cluster_id"])),
        "cc_rounds": rounds,
        "timings": timings,
    }
    return out


def spark_versions(spark) -> dict:
    import pyspark

    return {
        "pyspark": pyspark.__version__,
        "spark": spark.version,
        "master": spark.sparkContext.master,
        "driver_memory": spark.conf.get("spark.driver.memory"),
        "shuffle_partitions": spark.conf.get("spark.sql.shuffle.partitions"),
        "java": spark.sparkContext._jvm.System.getProperty("java.version"),
    }
