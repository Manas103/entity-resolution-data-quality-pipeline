# Entity Resolution and Data Quality Pipeline

[![CI](https://github.com/Manas103/entity-resolution-data-quality-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/Manas103/entity-resolution-data-quality-pipeline/actions/workflows/ci.yml)

A batch pipeline for master data that arrives from several disagreeing source systems. Each
incoming batch is checked against a schema contract (columns, types, and units by batch
median) and quarantined if it drifted; the remaining records are resolved into entities with
DuckDB blocking, a rule-based scorer and clustering; publish gates (freshness, completeness,
referential integrity, lineage coverage, a PII leak scan) decide whether the result is
released. Entity resolution runs on two execution paths, plain Python and PySpark, proven to
give identical results at 200,000 records, and the whole flow is an Airflow DAG whose
quarantine and gate outcomes are real branches and failures. Python, DuckDB, pandas, PySpark,
Airflow, Parquet; synthetic data throughout.

## Results

Counts are deterministic and reproduce exactly (`scripts/reproduce.sh`); timings are from a
shared desktop. Raw output for every number is in `docs/`.

| check | result |
|---|---|
| facility entity resolution, 200,000 records from 4 sources, 50,000 true entities | 99.98% precision, 99.71% recall; 1,584,777 candidate pairs, 12,620x fewer than all pairs |
| PySpark path vs Python path, same 200,000 records | identical candidate pairs, all 1,584,777 scores, all 49,482 clusters |
| Spark timing, `local[4]`, driver 4g | 23.9 s vs 18.0 s single-process; scoring 9.3 s vs 16.4 s |
| schema-drift quarantine | 31 of 31 seeded drifts (renamed, retyped, unit-swapped) caught, 0 of 20 clean batches held |
| publish gates and governance (12,000-record sample) | 30 of 30 seeded gate violations caught, 0 of 20 clean held, 100% lineage on 10 columns, 0 PII leaks |
| Airflow DAG, 7 scenarios via `dag.test()` | drifted batches quarantined and the rest published; every gate failure fails the run with nothing published |
| person (customer) profile, 200,000 records | 70.89% precision, 51.67% recall: name and birth year are not enough (see DESIGN.md) |
| material (spare-parts) profile, 60,000 records | inventory accuracy 15.0% naive to 86.4%; 199 of 200 obsolete parts; 37 of 300 seeded duplicates |
| tests | 288 passing (core, Spark differential, Airflow DAG) |

## What building it found

Details and measurements in [DESIGN.md](DESIGN.md).

- **A scoring feature was a constant.** The scorer read a street-name column that only the
  blocking step adds, and every caller passed records without it, so a 0.20-weight feature
  scored 100 on all 1.58M pairs. Found while listing the Spark path's inputs. Fixed: false
  positives fell from 1,063 to 64 pairs; recall moved from 99.73% to 99.71%.
- **"Deterministic" synthetic contacts changed between processes**: they were seeded with
  Python's per-process salted `hash()`, which would have made the DAG's PII scan compare against
  the wrong strings. Fixed with `crc32`, pinned by a test that runs three hash seeds.
- **The scorer crashed on a missing name under pandas 3**, which stores a blank string as NaN;
  found by running the suite on pandas 2.3 and 3.0. Missing text and capacities now mean the
  same thing on both stacks and on the Spark path.
- **A unit-swap detector fooled by overlapping sqft and sqm ranges**, fixed by checking batch
  medians against non-overlapping bands; a categorical dtype passing pandas' string check; a
  completeness gate that counted NaN as filled.
- **A fallback blocking pass running unconditionally** made the material profile worse than
  doing nothing (0.8% accuracy vs 15.0% naive); an evaluator that ran out of memory on a
  16,526-record cluster exposed a name pool too small to resolve people at all.

## Architecture

```
 landing/   ──> check_schema_drift ──> resolve_entities ──> check_publish_gates ──> published/
 (parquet,      contract: columns,      DuckDB blocking       freshness, completeness,  entities with
  per source)   types, unit medians     + rule scorer         referential integrity,    lineage per value,
                drifted -> quarantine/  + clustering;         lineage 100%, PII scan    PII masked
                                        Python or PySpark     fail -> run fails
```

## Running it

```bash
pip install -r requirements.txt
python -m pytest -q                                  # core tests; Spark/Airflow tests skip if not installed
python scripts/run_entity_resolution_benchmark.py    # 200,000 records, about 30 s
python scripts/run_schema_drift_benchmark.py
python scripts/run_governance_benchmark.py

bash scripts/setup_wsl_env.sh                        # Linux venv: Airflow 3.3.2 (constraints) + PySpark 4.2.1, Java 17+
python scripts/run_spark_entity_resolution_benchmark.py          # Python vs Spark, full scale
airflow dags test entity_resolution_pipeline -c '{"inject_gate_failure": "stale"}'
python scripts/run_airflow_scenarios.py               # all 7 scenarios, task states
bash scripts/reproduce.sh out/                       # every number in this README and DESIGN.md

docker build -t erdq . && docker run --rm erdq       # core + Spark tests in a container
```

## Layout

| path | what |
|---|---|
| `erdq/entities.py`, `sources.py`, `generator.py` | synthetic facility data: 50,000 entities, 4 corrupted source views |
| `erdq/blocking.py`, `similarity.py`, `matcher.py`, `evaluate.py`, `oracle.py` | blocking, scoring, clustering, pairwise metrics, exhaustive oracle |
| `erdq/spark_pipeline.py` | the PySpark execution path |
| `erdq/schema_contract.py`, `drift.py`, `drift_scenarios.py` | schema contract, drift quarantine, 31 seeded scenarios |
| `erdq/publish.py`, `pii.py`, `gates.py`, `gate_scenarios.py`, `contacts.py` | lineage, PII taxonomy and masking, publish gates |
| `erdq/pipeline_tasks.py`, `dags/` | the orchestrated steps and the Airflow DAG |
| `erdq/person*.py` | person (customer) profile, held-field resolution |
| `erdq/spareparts*.py` | material (spare-parts) profile, obsolescence detection |
| `scripts/` | benchmarks, parity run, Airflow scenarios, `reproduce.sh`, `setup_wsl_env.sh` |
| `sql/schema.sql` | target PostgreSQL schema (documented, not exercised) |
| `docs/` | raw output behind every number |

## Scope

- All data is synthetic and seeded; no real facility, person, part or company appears.
- Scorers are hand-weighted rules, not trained models. Blocking is checked against an
  exhaustive oracle on samples only.
- Spark runs in local mode on one machine; at 200,000 records it is not faster end to end. What
  is shown is a second execution path that is provably identical, not a cluster deployment.
- The DAG runs under `dag.test()` / `airflow dags test` with SQLite, not a scheduler.
- Nothing connects to PostgreSQL; gate thresholds are stated choices, not a real data contract.
