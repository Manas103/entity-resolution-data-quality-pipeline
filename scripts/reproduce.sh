#!/usr/bin/env bash
# Regenerates every number in README.md / DESIGN.md into an output directory.
#
#   bash scripts/reproduce.sh [out_dir]            # everything (about 7 minutes)
#   QUICK=1 bash scripts/reproduce.sh [out_dir]    # skip the full-scale Spark run
#
# Uses whatever `python` is first on PATH (or $PYTHON). The Spark and Airflow
# steps need the environment from scripts/setup_wsl_env.sh and are skipped
# with a note if pyspark / airflow are not importable. Counts, precision,
# recall and scenario outcomes are deterministic and must match docs/
# exactly; timings depend on the machine.
set -uo pipefail
cd "$(dirname "$0")/.."
OUT="${1:-out}"
PY="${PYTHON:-python}"
mkdir -p "$OUT"
status=0

run() {  # run <output file> <command...>
  local file="$1"; shift
  echo "== $* -> $OUT/$file"
  if ! "$@" > "$OUT/$file" 2>"$OUT/$file.stderr"; then
    echo "   FAILED (see $OUT/$file.stderr)"; status=1
  fi
}

run test_output.txt "$PY" -m pytest -v -p no:cacheprovider
# keep the local checkout path out of the committed output
sed -i "s#$(pwd)#<repo>#g" "$OUT/test_output.txt"
run entity_resolution_benchmark_output.txt "$PY" scripts/run_entity_resolution_benchmark.py
run street_name_feature_check_output.txt "$PY" scripts/check_street_name_feature.py
run schema_drift_benchmark_output.txt "$PY" scripts/run_schema_drift_benchmark.py
run governance_benchmark_output.txt "$PY" scripts/run_governance_benchmark.py
run person_resolution_benchmark_output.txt "$PY" scripts/run_person_resolution_benchmark.py
run person_drift_and_governance_benchmark_output.txt "$PY" scripts/run_person_drift_and_governance_benchmark.py
run spareparts_benchmark_output.txt "$PY" scripts/run_spareparts_benchmark.py

if "$PY" -c "import pyspark" 2>/dev/null; then
  if [ -z "${QUICK:-}" ]; then
    run spark_parity_full_output.txt "$PY" scripts/run_spark_entity_resolution_benchmark.py
  fi
  run spark_parity_3000_output.txt "$PY" scripts/run_spark_entity_resolution_benchmark.py --entities 3000
else
  echo "== pyspark not importable; Spark parity runs skipped"
fi

if "$PY" -c "import airflow" 2>/dev/null; then
  echo "== airflow scenarios -> $OUT/airflow_dag_runs_output.txt"
  "$PY" scripts/run_airflow_scenarios.py --out "$OUT/airflow_dag_runs_output.txt" > "$OUT/airflow_task_logs.txt" 2>&1 || status=1
else
  echo "== airflow not importable; DAG scenario runs skipped"
fi

find "$OUT" -name '*.stderr' -size 0 -delete
exit $status
