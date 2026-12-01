#!/usr/bin/env python
"""Triggers the Airflow DAG once per scenario with `dag.test()` (no
scheduler, throwaway SQLite metadata DB) and prints the task states Airflow
recorded for each run, plus the drift and gate verdicts.

    python scripts/run_airflow_scenarios.py [--entities 2000] [--engine python|spark] [--out FILE]

Airflow's own task logs go to stdout; the summary is written to --out (or
printed after a SUMMARY marker at the end).

Needs apache-airflow (see scripts/setup_wsl_env.sh).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SCENARIOS = [
    ("clean", {}),
    ("drift: unit_swap", {"inject_drift": "unit_swap"}),
    ("drift: renamed_column", {"inject_drift": "renamed_column"}),
    ("drift: every_source", {"inject_drift": "every_source"}),
    ("gate: stale", {"inject_gate_failure": "stale"}),
    ("gate: incomplete", {"inject_gate_failure": "incomplete"}),
    ("gate: referential_integrity", {"inject_gate_failure": "referential_integrity"}),
]
ORDER = ["ingest", "check_schema_drift", "quarantine_batches", "resolve_entities",
         "check_publish_gates", "publish", "block_publish"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--entities", type=int, default=2000)
    ap.add_argument("--engine", default="python", choices=["python", "spark"])
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    lines: list[str] = []
    say = lines.append

    home = tempfile.mkdtemp(prefix="erdq_airflow_home_")
    runs = Path(tempfile.mkdtemp(prefix="erdq_runs_"))
    os.environ.update({"AIRFLOW_HOME": home, "AIRFLOW__CORE__LOAD_EXAMPLES": "False",
                       "AIRFLOW__CORE__DAGS_FOLDER": str(REPO / "dags")})
    subprocess.run([sys.executable, "-m", "airflow", "db", "migrate"], check=True, capture_output=True)
    import airflow

    spec = importlib.util.spec_from_file_location("erdq_dag", REPO / "dags" / "entity_resolution_pipeline.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    dag = mod.dag_object
    say(f"apache-airflow {airflow.__version__}, dag.test(), {args.entities:,} entities per run, engine {args.engine}\n")

    for name, extra in SCENARIOS:
        conf = {"n_entities": args.entities, "seed": 20260401, "engine": args.engine, "inject_drift": "none",
                "inject_gate_failure": "none", "run_root": str(runs), **extra}
        t = time.perf_counter()
        dr = dag.test(run_conf=conf)
        took = time.perf_counter() - t
        states = {ti.task_id: str(ti.state) for ti in dr.get_task_instances()}
        run_dir = runs / re.sub(r"[^A-Za-z0-9_.-]", "_", dr.run_id)
        say(f"=== {name}: DAG run {dr.state} ({took:.1f}s) ===")
        for task_id in ORDER:
            say(f"  {task_id:22s} {states.get(task_id)}")
        q = run_dir / "quarantine" / "report.json"
        if q.exists():
            rep = json.loads(q.read_text())
            say(f"  drift: clean={rep['clean']} quarantined={rep['quarantined']} "
                f"rows in/out={rep['total_in']}/{rep['total_out']}")
        m = run_dir / "resolved" / "metrics.json"
        if m.exists():
            met = json.loads(m.read_text())
            say(f"  resolved: {met['records']:,} records -> {met['clusters']:,} clusters, "
                f"precision {met['precision'] * 100:.2f}%, recall {met['recall'] * 100:.2f}%")
        g = run_dir / "gates" / "report.json"
        if g.exists():
            rep = json.loads(g.read_text())
            say(f"  gates: passed={rep['passed']} blocked_batches={rep['blocked_batches']} "
                f"lineage_complete={rep['lineage_complete']} pii_leaks={rep['pii_leaks']}")
            for s in rep["blocked_batches"]:
                say(f"    {rep['batch_reports'][s]['summary']}")
        say(f"  published/: {'written' if (run_dir / 'published').exists() else 'absent'}\n")

    shutil.rmtree(home, ignore_errors=True)
    shutil.rmtree(runs, ignore_errors=True)
    text = "\n".join(lines) + "\n"
    if args.out:
        Path(args.out).write_text(text)
    else:
        print("\n=== SUMMARY ===\n" + text)


if __name__ == "__main__":
    main()
