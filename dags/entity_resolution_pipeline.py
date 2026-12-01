"""Airflow DAG: ingest -> schema-drift quarantine -> entity resolution ->
publish gates -> publish.

Branching is real Airflow control flow, not log messages:

- `check_schema_drift` is a branch task. Quarantined batches send the run
  through `quarantine_batches` (which records them and fails the run only
  if nothing clean is left); clean batches continue to `resolve_entities`.
  Both can run in the same DAG run when some sources drift and others do
  not.
- `check_publish_gates` is a branch task. If every input batch passes the
  freshness / completeness / referential-integrity gates, lineage is
  complete and the PII scan finds nothing, it follows `publish`; otherwise
  it follows `block_publish`, which raises AirflowFailException, so the
  DAG run ends failed and nothing is written to published/.

Every task is a thin wrapper over erdq.pipeline_tasks, which holds the
logic and is tested without Airflow. Run without a scheduler:

    airflow dags test entity_resolution_pipeline -c '{"inject_drift": "unit_swap"}'

Params: n_entities (default 2,000, about 8,000 records), seed, engine
("python" or "spark"), inject_drift, inject_gate_failure, run_root.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime
from pathlib import Path

from airflow.sdk.exceptions import AirflowFailException
from airflow.sdk import Param, dag, get_current_context, task

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from erdq import pipeline_tasks as steps  # noqa: E402


def _run_dir() -> str:
    ctx = get_current_context()
    root = ctx["params"]["run_root"] or os.environ.get("ERDQ_RUN_ROOT", "/tmp/erdq_runs")
    run_id = re.sub(r"[^A-Za-z0-9_.-]", "_", ctx["run_id"])
    return str(Path(root) / run_id)


@dag(
    dag_id="entity_resolution_pipeline",
    schedule=None,
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["entity-resolution", "data-quality"],
    params={
        "n_entities": Param(2000, type="integer", minimum=50),
        "seed": Param(20260401, type="integer"),
        "engine": Param("python", enum=["python", "spark"]),
        "inject_drift": Param("none", enum=sorted(steps.DRIFT_INJECTIONS)),
        "inject_gate_failure": Param("none", enum=sorted(steps.GATE_INJECTIONS)),
        "run_root": Param("", type="string"),
    },
)
def entity_resolution_pipeline():
    @task
    def ingest() -> dict:
        p = get_current_context()["params"]
        return steps.ingest(_run_dir(), p["n_entities"], p["seed"], p["inject_drift"], p["inject_gate_failure"])

    @task.branch
    def check_schema_drift(landed: dict) -> list[str]:
        result = steps.check_drift(_run_dir())
        get_current_context()["ti"].xcom_push(key="drift", value=result)
        branches = []
        if result["quarantined"]:
            branches.append("quarantine_batches")
        if result["clean"]:
            branches.append("resolve_entities")
        return branches

    @task
    def quarantine_batches() -> dict:
        ti = get_current_context()["ti"]
        result = ti.xcom_pull(task_ids="check_schema_drift", key="drift")
        held = {s: result["reports"][s]["summary"] for s in result["quarantined"]}
        print("quarantined batches:", held)
        if not result["clean"]:
            raise AirflowFailException(f"every batch was quarantined; nothing to resolve: {held}")
        return held

    @task
    def resolve_entities() -> dict:
        p = get_current_context()["params"]
        return steps.resolve(_run_dir(), engine=p["engine"])

    @task.branch
    def check_publish_gates(resolved: dict) -> str:
        result = steps.check_gates(_run_dir(), seed=get_current_context()["params"]["seed"])
        get_current_context()["ti"].xcom_push(key="gates", value=result)
        return "publish" if result["passed"] else "block_publish"

    @task
    def publish() -> dict:
        return steps.publish(_run_dir())

    @task
    def block_publish() -> None:
        result = get_current_context()["ti"].xcom_pull(task_ids="check_publish_gates", key="gates")
        raise AirflowFailException(f"publish blocked by gates: {result}")

    landed = ingest()
    drift_branch = check_schema_drift(landed)
    resolved = resolve_entities()
    drift_branch >> [quarantine_batches(), resolved]
    gate_branch = check_publish_gates(resolved)
    gate_branch >> [publish(), block_publish()]


dag_object = entity_resolution_pipeline()

if __name__ == "__main__":
    dag_object.test()
