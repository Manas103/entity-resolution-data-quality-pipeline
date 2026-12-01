"""Runs the Airflow DAG end to end with Airflow's own `dag.test()`, no
scheduler or webserver, against a throwaway SQLite metadata database.

Each test triggers one DAG run with a different failure injected at ingest
and asserts the task states Airflow recorded: which branch ran, which was
skipped, which task failed, and the final DAG-run state. Skipped when
Airflow is not installed (the core CI job); the airflow CI job runs it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

if importlib.util.find_spec("airflow") is None:
    pytest.skip("apache-airflow not installed", allow_module_level=True)

REPO = Path(__file__).resolve().parent.parent
_HOME = tempfile.mkdtemp(prefix="erdq_airflow_home_")
# Airflow reads its configuration when first imported, so the environment
# has to be in place before anything below imports it.
os.environ.update({
    "AIRFLOW_HOME": _HOME,
    "AIRFLOW__CORE__LOAD_EXAMPLES": "False",
    "AIRFLOW__CORE__DAGS_FOLDER": str(REPO / "dags"),
})
subprocess.run([sys.executable, "-m", "airflow", "db", "migrate"], check=True, capture_output=True)

spec = importlib.util.spec_from_file_location("erdq_dag", REPO / "dags" / "entity_resolution_pipeline.py")
dag_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dag_module)
DAG = dag_module.dag_object

N = 400  # entities per test run, about 1,600 records


@pytest.fixture(scope="module")
def run_root():
    root = Path(tempfile.mkdtemp(prefix="erdq_runs_"))
    yield root
    shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(_HOME, ignore_errors=True)


def _run(run_root: Path, **conf):
    # every param is passed on every run: dag.test() keeps conf values from
    # an earlier call on the same DAG object for keys a later call omits
    conf = {"n_entities": N, "seed": 20260401, "engine": "python", "inject_drift": "none",
            "inject_gate_failure": "none", "run_root": str(run_root), **conf}
    dr = DAG.test(run_conf=conf)
    states = {ti.task_id: str(ti.state) for ti in dr.get_task_instances()}
    run_dir = run_root / re.sub(r"[^A-Za-z0-9_.-]", "_", dr.run_id)
    return str(dr.state), states, run_dir


def test_dag_shape():
    assert set(DAG.task_ids) == {
        "ingest", "check_schema_drift", "quarantine_batches", "resolve_entities",
        "check_publish_gates", "publish", "block_publish",
    }
    assert DAG.get_task("check_schema_drift").downstream_task_ids == {"quarantine_batches", "resolve_entities"}
    assert DAG.get_task("check_publish_gates").downstream_task_ids == {"publish", "block_publish"}
    assert DAG.get_task("resolve_entities").upstream_task_ids == {"check_schema_drift"}


def test_clean_run_publishes(run_root):
    state, ti, run_dir = _run(run_root)
    assert state == "success"
    assert ti["publish"] == "success"
    assert ti["block_publish"] == "skipped"
    assert ti["quarantine_batches"] == "skipped"
    assert (run_dir / "published" / "entities.jsonl").exists()
    report = json.loads((run_dir / "gates" / "report.json").read_text())
    assert report["passed"] and report["pii_leaks"] == 0 and report["lineage_complete"]


@pytest.mark.parametrize("drift,source", [("unit_swap", "wms"), ("renamed_column", "erp"), ("changed_type", "utility")])
def test_drifted_batch_is_quarantined_and_the_rest_publish(run_root, drift, source):
    state, ti, run_dir = _run(run_root, inject_drift=drift)
    assert state == "success"
    assert ti["quarantine_batches"] == "success"
    assert ti["resolve_entities"] == "success"
    assert ti["publish"] == "success"
    assert (run_dir / "quarantine" / f"{source}.parquet").exists()
    assert not (run_dir / "staged" / f"{source}.parquet").exists()
    metrics = json.loads((run_dir / "resolved" / "metrics.json").read_text())
    assert source not in metrics["sources"] and len(metrics["sources"]) == 3


def test_every_batch_quarantined_fails_the_run(run_root):
    state, ti, run_dir = _run(run_root, inject_drift="every_source")
    assert state == "failed"
    assert ti["quarantine_batches"] == "failed"
    assert ti["resolve_entities"] == "skipped"
    assert ti["publish"] == "skipped"
    assert not (run_dir / "published").exists()


@pytest.mark.parametrize("gate,source", [("stale", "insurance"), ("incomplete", "wms"), ("referential_integrity", "erp")])
def test_gate_failure_blocks_publish_and_fails_the_run(run_root, gate, source):
    state, ti, run_dir = _run(run_root, inject_gate_failure=gate)
    assert state == "failed"
    assert ti["check_publish_gates"] == "success"
    assert ti["block_publish"] == "failed"
    assert ti["publish"] == "skipped"
    assert not (run_dir / "published").exists()
    report = json.loads((run_dir / "gates" / "report.json").read_text())
    assert report["blocked_batches"] == [source]


def test_spark_engine_matches_python_engine(run_root):
    pytest.importorskip("pyspark")
    if not (shutil.which("java") or os.environ.get("JAVA_HOME")):
        pytest.skip("no Java runtime for Spark")
    _, ti_py, dir_py = _run(run_root, engine="python")
    state, ti_sk, dir_sk = _run(run_root, engine="spark")
    assert state == "success" and ti_sk["publish"] == "success"
    a = pd.read_parquet(dir_py / "resolved" / "clusters.parquet").sort_values("record_id").reset_index(drop=True)
    b = pd.read_parquet(dir_sk / "resolved" / "clusters.parquet").sort_values("record_id").reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)
