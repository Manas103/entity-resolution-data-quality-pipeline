#!/usr/bin/env bash
# Builds the Linux virtualenv used for the Spark and Airflow runs:
# Python 3.10 (Ubuntu 22.04), Airflow 3.3.2 under its constraints file,
# PySpark 4.2.1 (needs Java 17+; the measured runs used OpenJDK 21).
#   bash scripts/setup_wsl_env.sh [venv_dir]
set -euo pipefail
VENV="${1:-$HOME/venvs/erdq}"
PYV="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
CONSTRAINTS="https://raw.githubusercontent.com/apache/airflow/constraints-3.3.2/constraints-${PYV}.txt"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q "apache-airflow==3.3.2" -r "$HERE/requirements-airflow.txt" --constraint "$CONSTRAINTS"
"$VENV/bin/pip" install -q -r "$HERE/requirements-spark.txt" --constraint "$CONSTRAINTS"
"$VENV/bin/python" -c "import airflow, pyspark, pandas; print('airflow', airflow.__version__, 'pyspark', pyspark.__version__, 'pandas', pandas.__version__)"
