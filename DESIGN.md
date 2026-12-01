# Design notes

Long-form companion to the README: what each layer does, why it is built the way it is, what
went wrong while building it, and every measured number with the file it came from. All data
is synthetic; see "Scope" at the end.

## 1. The shape of the system

Master data arrives from several source systems that were never designed to agree: different
identifier schemes, spellings, units, missing fields. The pipeline has four layers, and the
same engine is applied to three master-data profiles.

```
 landing batches ──> schema-drift quarantine ──> entity resolution ──> publish gates ──> published entities
 (one per source)    contract: columns, types,   blocking, scoring,    freshness, completeness,   lineage per value,
                     unit (batch median)         clustering            referential integrity,     PII masked
                     bad batch -> quarantine     Python or Spark       lineage 100%, 0 PII leaks
```

| profile | sources | records | true entities | what makes it hard |
|---|---|---|---|---|
| facility (sites) | WMS, ERP, utility billing, insurance | 200,000 | 50,000 | units (sqft/sqm, lbs/kg), OCR typos, a utility naming convention built from the city |
| person (customers) | loyalty, support, survey, warranty | 200,000 | 50,000 | names collide; two feeds never carry a phone number |
| material (spare parts) | storeroom counts, purchase orders, equipment BOM | 60,000 | 15,000 | four part-number conventions, seeded duplicates and obsolete parts |

The facility profile is the main one: it has the governance layer, the Spark execution path
and the Airflow DAG. The person and material profiles reuse the clustering core and the drift
and held-field patterns, and mostly show where the approach stops working.

## 2. Facility entity resolution

### Data

`erdq/entities.py` draws 50,000 true facilities (name, address, capacity in sqft, payload in
lbs). `erdq/sources.py` renders each source's corrupted view: WMS is nearly clean; ERP stores
sqm/kg, full street-type words and OCR character confusions; utility truncates names, blanks
5% of zips, rounds capacity to the nearest 1,000 and names 40% of its records
`"{city} DC #{n}"`; insurance clips names to 30 characters and transposes characters in 8% of
addresses. Records are drawn with replacement, so a facility can appear zero, one or several
times per source.

### Blocking: two cheap passes

A naive comparison is C(200,000, 2) = 19,999,900,000 pairs. `erdq/blocking.py` unions two
DuckDB self-joins: state + zip3, and state + street number. Zip survives every source except
utility's blanks; the house number survives every source's corruption except a rare
transposition landing inside it. Result: 1,584,777 candidate pairs, a 12,620x reduction. A
third pass on soundex(street name) was tried and dropped: the street-name vocabulary is 20
words, so it produces tens of millions of pairs for almost no recall.

### Scoring and clustering

`erdq/similarity.py` is a weighted rule scorer over six inspectable sub-scores (name 0.30,
street name 0.20, zip 0.15, capacity 0.15, city 0.10, payload 0.10), with a hard veto on a
state mismatch and a 72.0 threshold. A sub-score that cannot be computed (a blank zip) is
dropped and its weight redistributed, rather than counted as a match or a mismatch. Capacity
and payload are compared after unit normalization using the unit each source's data
dictionary declares. `erdq/matcher.py` clusters with union-find over the pairs at or above
the threshold; every record gets a cluster, singletons included.

Pairwise precision and recall against the seeded `entity_id` (`erdq/evaluate.py`) give a
cluster that gets 9 of 10 members right partial credit. `cluster_precision_recall` computes the
same numbers from a contingency table instead of materialized pair sets, so a badly
over-merged clustering cannot exhaust memory (section 7 is where that happened).

### Results (200,000 records)

From `docs/entity_resolution_benchmark_output.txt`:

| metric | value |
|---|---|
| candidate pairs after blocking | 1,584,777 (12,620x fewer than all pairs) |
| true match pairs | 400,355 |
| predicted match pairs | 399,238 |
| false positive pairs | 64 |
| false negative pairs | 1,181 |
| precision / recall | 99.98% / 99.71% |
| predicted clusters (true: 50,000) | 49,482 |

1,177 of the 1,181 false-negative pairs (99.7%) have a city-style utility name on one side.
`"Tampa DC #3"` shares almost no text with `"Harbor Logistics Hub"`, and name carries the
largest weight, so those true matches land just under 72, more often when the record also has
a blank zip. Raising the name weight or lowering the threshold to catch them would raise
false positives elsewhere; it is left as a disclosed gap.

## 3. What building this found

Every number was re-measured while turning this into one coherent project. Three bugs came out
of that, each confirmed by a measurement before it was fixed.

### The street-name feature was a constant for every pair

Writing the Spark path meant listing exactly which columns the scorer reads, and one of them,
`_street_name`, is not a source column: `blocking.add_blocking_keys` adds it. Every facility
caller (`run_entity_resolution_benchmark.py`, the governance benchmark, the tests) passed the
unkeyed records to `score_candidate_pairs`, so `rec.get("_street_name")` was `None` on both
sides, both became `""`, and `fuzz.ratio("", "")` is 100. The 0.20-weight street-name
sub-score was 100 for all 1,584,777 candidate pairs, including the 1,184,452 that are not
matches. Nothing failed, because the oracle test used the same unkeyed records and agreed with
itself.

Fix: `similarity.street_name_for` always derives the street name from the record's own
`street_address` (cached), so the score no longer depends on which frame a caller passes. A
regression check, `scripts/check_street_name_feature.py`, scores every candidate pair once and
evaluates both behaviors from the same feature vectors at the unchanged 72.0 threshold
(`docs/street_name_feature_check_output.txt`):

| | false positive pairs | false negative pairs | precision | recall |
|---|---|---|---|---|
| street-name sub-score constant 100 (before) | 1,063 | 1,091 | 99.73% | 99.73% |
| street name parsed from each address (after) | 64 | 1,181 | 99.98% | 99.71% |

With the feature real, 25.97% of candidate pairs have identical street names (358,399 of the
400,325 true-match candidates, 53,107 of the 1,184,452 non-matches), so it does what its
weight says: false positives fall by 94%, at the cost of 90 more false-negative pairs, mostly
ERP records whose OCR noise lands in the street name. The threshold was not re-tuned.

### Synthetic contacts differed between processes

`erdq/contacts.py` seeded each record's synthetic contact with
`base_seed * 1_000_003 + hash(record_id)`. Python salts `str` hashes per process
(`PYTHONHASHSEED`), so the "deterministic, keyed off record_id" contacts were different in
every process. Within one benchmark run that is invisible. In the Airflow DAG it is not: the
gate task and any later re-scan run in different processes, so a PII scan would compare
published values against raw strings that were never the ones masked, and pass for the wrong
reason. Confirmed by generating `REC-0000001`'s contact twice under `PYTHONHASHSEED=1` and
`=2` (different names and emails), fixed with `zlib.crc32`, and pinned by
`tests/test_contacts.py::test_generate_contacts_is_identical_across_processes`, which runs the
generator in three subprocesses with different hash seeds.

### The scorer crashed on a missing name under pandas 3

The deterministic numbers were checked on two stacks: WSL2 Ubuntu with Python 3.10 and pandas
2.3.3, and Windows with Python 3.12 and pandas 3.0.5. Every benchmark count matched, but one
pipeline test failed only on pandas 3: the incomplete-batch scenario blanks `facility_name` on
half the WMS rows, and pandas 3's string dtype stores that blank as NaN where pandas 2's object
dtype kept `""`. `normalize_name` tested `if not name`, NaN is truthy, and scoring died with
`'float' object has no attribute 'lower'`. The same field reaches the Spark path as `None`, and
a missing capacity as NaN scored 0 instead of being dropped from the weighted average. Fixed with
one rule, `normalize.text_or_empty` (None, NaN and `""` all mean missing) and a NaN check in
`normalize_capacity`; pinned by
`tests/test_normalize_similarity.py::test_missing_text_scores_the_same_as_none_nan_or_empty` and
by a Spark parity test that scores records with NaN and null text on both paths. The generated
data has no NaN text, so no benchmark number changed.

### Earlier findings that still hold

- **The unit-swap detector was fooled by its own bounds.** The first `schema_contract.py`
  set plausible ranges from the generator's per-entity bounds (5,000 to 800,000 sqft). In sqm
  that range is about 465 to 74,320, which overlaps the low end of the sqft range, so a single
  swapped value is indistinguishable from a small real facility; 9 of 10 unit-swap scenarios
  passed as clean. Sampling the median of many 400-record batches showed a narrow, stable band
  (32,500 to 40,300 sqft, 474,000 to 625,000 lbs). `CANONICAL_RANGES` now holds
  non-overlapping batch-median bands per unit, and all 10 are caught with no false holds.
- **A categorical column passed pandas' string check.** `is_string_dtype` is true for a
  `category` dtype with string categories, which is a real type change. `_is_string_like`
  excludes `CategoricalDtype` first.
- **The completeness gate counted NaN as populated.** `str(float("nan"))` is `"nan"`, not empty,
  so a blanked float column read as 100% complete. Changed to `pd.notna`. This one was caught by
  reading the diff, before the first test run, not by a failing test.
- **Material profile: a fallback blocking pass ran unconditionally** and produced 13,417,503
  candidate pairs and 0.8% inventory accuracy (section 8).
- **Person profile: the evaluator ran out of memory** on a 16,526-member cluster, which turned
  out to be a data-generation defect (section 7).

## 4. Spark execution path

`erdq/spark_pipeline.py` runs the same three stages as Spark DataFrame work, in local mode.

- **Blocking keys in native Spark SQL, no UDF.** `parse_address` is ported to `split` on
  whitespace, `filter` out empty tokens, `slice`/`array_join` for the street name, a literal
  `create_map` built from the same street-type lookup table, `regexp_replace` for trailing dots,
  and `try_element_at` (Spark 4 runs with ANSI mode on, where `element_at` on a missing index
  or map key throws instead of returning null).
- **Blocking joins** are two equi-joins with `a.record_id < b.record_id`, unioned and
  de-duplicated: the DuckDB query, expressed as DataFrame joins.
- **Scoring runs the existing scorer in Spark's Python workers** via `mapInPandas` over Arrow
  batches. The scorer is rapidfuzz rule code; a second implementation in Spark SQL would be a
  second scorer to keep in sync, and Spark's built-in `levenshtein` is a different metric from
  rapidfuzz's normalized Indel ratio. With one scorer, the paths can only disagree in blocking
  or clustering, which is what the differential test is aimed at.
- **Clustering is connected components by min-label propagation.** Each record starts labeled
  with its own `record_id`; each round, every record takes the minimum of its label and its
  neighbors' labels; the loop stops when nothing changes. Each round is materialized with an
  eager `localCheckpoint`, so the query plan does not grow with the round count. The final
  label is the smallest member `record_id`. Union-find picks arbitrary roots, so comparisons
  canonicalize both sides to the smallest member (`matcher.canonical_clusters`).
- Workers are pinned to the driver's interpreter (`PYSPARK_PYTHON`) and get the repository on
  `PYTHONPATH`; the first test run failed because workers started the system `python3`, which
  had no `jellyfish`.

### Differential test

`tests/test_spark_parity.py` runs both paths on 6,000 records and compares each stage
separately so a failure names the stage: blocking keys per record (plus a hand-written set of
malformed addresses: empty, whitespace, two tokens, repeated spaces, trailing dots, unknown
street types, `None`), the candidate-pair set, every pair's score with exact float equality,
the cluster partition, and precision/recall. A chain-graph test checks that label
propagation reaches the far end of a 12-node path. To check the test can fail, two mutations
were applied by hand (dropping the street-number join, and changing the trailing-dot regex):
6 of the 7 tests at the time failed, and the file was restored.

### Full-scale parity and timing

`scripts/run_spark_entity_resolution_benchmark.py` runs both paths on the full 200,000 records
in one process and compares them (`docs/spark_parity_full_output.txt`):

| | Python path (one process) | Spark path (`local[4]`) |
|---|---|---|
| blocking | 1.08 s (DuckDB) | 5.41 s |
| scoring | 16.41 s | 9.26 s |
| clustering | 0.47 s (union-find) | 6.16 s (4 label-propagation rounds) |
| loading 200,000 records into Spark | | 3.10 s |
| total, excluding the 3.21 s session start | 17.96 s | 23.93 s |
| candidate pairs | 1,584,777 | 1,584,777, the same set (0 only on one side) |
| pair scores | | identical, max absolute difference 0.0 over 1,584,777 pairs |
| clusters | 49,482 | 49,482, 0 records assigned differently |
| precision / recall | 99.98% / 99.71% | 99.98% / 99.71% |

The same comparison on 12,000 records is identical too (`docs/spark_parity_3000_output.txt`;
CI runs it on every push).

Machine: AMD Ryzen 7 7800X3D (8 cores, 16 threads), WSL2 Ubuntu 22.04 with 12 logical CPUs and
11.7 GiB visible, Python 3.10.12, PySpark 4.2.1, OpenJDK 21, `local[4]`, driver memory 4g,
8 shuffle partitions. The desktop was shared with other work during the run, so the timings
are indicative only. At this size Spark's fixed costs (session start, shipping 200,000 rows
through Arrow, shuffles) eat most of what four cores buy; the scoring stage, which is the one
that parallelizes, is the only one where Spark is faster.

## 5. Orchestration with Airflow

`dags/entity_resolution_pipeline.py` (Airflow 3.3.2, TaskFlow API) runs
ingest -> schema-drift check -> entity resolution -> publish gates -> publish. Each task is a
thin wrapper over `erdq/pipeline_tasks.py`, which holds the logic, reads and writes parquet
under a per-run directory, and is tested without Airflow (`tests/test_pipeline_tasks.py`).

```
 ingest ──> check_schema_drift ─┬─> quarantine_batches        (fails the run only if nothing clean is left)
            (branch)            └─> resolve_entities ──> check_publish_gates ─┬─> publish
                                    python | spark       (branch)            └─> block_publish  (AirflowFailException)
```

Decisions:

- **Drift quarantines per batch; gates block the whole publish.** A drifted batch can be set
  aside and the other sources still resolved, because nothing downstream has seen it. Publish
  gates run after resolution, and every resolved entity can draw on every input batch, so one
  stale or incomplete batch taints the whole output: the run fails and `published/` is never
  written.
- **Gates run after resolution, not before**, because two of them are about the output:
  lineage must cover every populated column and an exact-match scan of every string in the
  published values and lineage must find none of the raw contact strings.
- **Failures are injected at ingest** (`inject_drift`, `inject_gate_failure` params), so every
  later task sees them exactly as it would see bad upstream data.
- Branch outcomes are Airflow task states (`success`, `skipped`, `failed`) and the DAG-run state,
  which is what the tests assert.

Tests use Airflow's own `dag.test()` against a throwaway SQLite metadata database, no scheduler
(`tests/test_airflow_dag.py`, 10 tests). One harness finding: `dag.test(run_conf=...)` called
repeatedly on the same DAG object kept conf keys from earlier calls that a later call omitted,
so after the "every source drifts" run, every later run silently ran with every source
drifting. The tests now pass every param on every run.

`scripts/run_airflow_scenarios.py` runs seven scenarios at 2,000 entities (8,000 records) and
prints the recorded task states (`docs/airflow_dag_runs_output.txt`):

| scenario | DAG run | quarantine_batches | resolve_entities | publish | block_publish | what happened |
|---|---|---|---|---|---|---|
| clean | success | skipped | success | success | skipped | 8,000 records, 1,991 entities published |
| drift: unit swap on WMS | success | success | success | success | skipped | WMS quarantined, 5,200 records from 3 sources resolved and published |
| drift: renamed column on ERP | success | success | success | success | skipped | ERP quarantined, 5,600 records resolved and published |
| drift: every source | failed | failed | skipped | skipped | skipped | all 4 batches quarantined, nothing to resolve |
| gate: stale insurance batch | failed | skipped | success | skipped | failed | freshness gate blocked insurance, nothing published |
| gate: incomplete WMS batch | failed | skipped | success | skipped | failed | completeness gate blocked WMS, nothing published |
| gate: wrong city for state, ERP | failed | skipped | success | skipped | failed | referential-integrity gate blocked ERP |

Rows in equal rows out (8,000 / 8,000) in every run that reached the drift check, and every
run that reached the gates found complete lineage and 0 PII leaks.

The incomplete-batch scenario shows why the gate exists: blanking `facility_name` on half the
WMS rows drops recall on that run from 99.74% to 70.37%, and the run is blocked rather than
published.

## 6. Schema-drift quarantine and the governance layer

### Drift

`erdq/schema_contract.py` is the data dictionary: column names, logical types, and the unit
each source declares for its two capacity columns. `erdq/drift.py` checks a batch for three
categories: a contract column missing (renamed), a dtype that no longer satisfies the logical
type (including categoricals), and a unit swap, detected on the batch median against the
non-overlapping bands described in section 3. Detection never looks at single rows for units,
so a few legitimate outliers cannot quarantine a batch. `route_batches` raises if
`total_in != total_out`, and a test monkeypatches the concatenation to prove that assertion is
reachable.

From `docs/schema_drift_benchmark_output.txt`: 31 of 31 seeded drifts quarantined (11 renamed,
10 retyped, 10 unit swaps), 0 of 20 clean batches held, 20,400 rows in and 20,400 out.

### Governance: lineage, PII, gates

- **Lineage is per value.** `erdq/publish.py` stores `output_column -> [LineageRef]`, so "who
  said the capacity was 41,200 sqft" returns the records that fed that median, not the whole
  cluster. Text fields take the mode (normalized for comparison, reported as an original
  value); capacities take the median after unit normalization; the published contact is one
  real record chosen by fixed source priority rather than an average no person holds.
- **PII is masked at the point of assignment.** `build_published_entity` calls `mask_field` when
  it assigns the value; there is no unmasked intermediate. `erdq/pii.py` classifies every
  column (direct identifier, quasi-identifier, non-PII) and fails closed on unknown columns.
- **Gates are a separate layer from drift.** A batch can satisfy the contract and still be
  three weeks stale, half empty in a required column, or claim a city in the wrong state.
  `erdq/gates.py` checks freshness (more than 10% of rows older than 14 days), completeness
  (95% non-blank in required columns) and referential integrity (city valid for its state,
  built from the same reference table the generator uses, so the two cannot drift apart).

From `docs/governance_benchmark_output.txt` (3,000 entities, 12,000 records, same generator and
per-source ratios as the full set; this layer is pure-Python per-entity work downstream of
matching): 2,963 published entities, 100% lineage coverage on all 10 output columns (zip5 has
2,951 values because 12 clusters have only blank zips), 0 PII leaks, 30 of 30 seeded gate
violations caught (10 per gate), 0 of 20 clean batches held.

## 7. Person profile (customer master data)

`erdq/person.py` generates 50,000 people and four feeds: a loyalty system (full name, phone,
declared age), a support system ("Last, First" names, sometimes truncated, date of birth, no
phone), a survey system (first initial and last name or last name only, a birth year derived
from an age band, no phone), and a warranty system (name, phone in a different format, birth
year from a form). `erdq/person_matching.py` blocks on three passes (last-name soundex + first
initial + birth decade; phone last 4; and a surname-only pass restricted to records with no
first-name signal), scores name 0.45, birth year 0.30, phone 0.25, and clusters with the same
union-find. Personal fields are never merged: `erdq/person_held_resolution.py` keeps every
member's value, masked, with its source, so a reviewer sees that two systems disagree.

Findings, in the order they happened:

1. **MemoryError in the evaluator.** Materializing within-cluster pairs crashed on one predicted
   cluster of 16,526 records. Replaced with the contingency-table identity (section 2), which is
   O(n) regardless of cluster size; an evaluator that crashes on a bad clustering hides the bad
   clustering.
2. **The name pool made the problem unsolvable.** With 36 x 36 names, about 38.6 people share
   each full name; adding a birth decade still leaves about 4.8 different people per block.
   Clustering each blocking pass alone showed the tightest pass already merged 4,027 distinct
   people. The pool was widened to 177 x 136 (24,072 combinations).
3. **Single-link clustering chains.** Even then, a threshold sweep traced a frontier, not a
   cliff (75: 0.5% precision / 90% recall; 88: 26% / 64%; 93: 71% / 52%; 95: 90% / 38%). A few
   weak edges fuse thousands of records, and half the records (support and survey feeds) have no
   phone, the one high-cardinality signal. Reciprocal-nearest-neighbor clustering reached 83.7%
   precision but 12.5% recall. The threshold is 93.0, the highest-F1 point (0.60).

Results (`docs/person_resolution_benchmark_output.txt`,
`docs/person_drift_and_governance_benchmark_output.txt`): 2,931,575 candidate pairs (6,822x
reduction), precision 70.89%, recall 51.67%, 87,945 predicted clusters for 50,000 people; 31 of
31 seeded drifts quarantined with 0 of 20 clean batches held; 0 raw personal identifiers found
in 87,945 held records scanned against 138,613 raw strings. The honest reading: name plus a
noisy birth year is not enough evidence for person matching at this population size, and
closing the gap needs a unique identifier on more of the feeds, not a better threshold.

## 8. Material profile (spare-parts master data)

`erdq/spareparts.py` generates 2,000 equipment units, 15,000 materials and 60,000 records from
a storeroom count system, purchase-order history and equipment bills of materials, with four
part-number conventions (`SEW-04821-A3`, `SEW 04821`, `sew04821a3`, `04821-A3/SEW`), 300 seeded
duplicate pairs forced through each source's heaviest corruption, 200 materials whose only
parent equipment is decommissioned, and a 300-material negative control that must not be
flagged. `part_number_match_score` is graded (a missing revision still scores at least 95 when
the digit core agrees), the manufacturer code is read from the part number because the
free-text column is blank 30 to 70% of the time, and disagreeing fields are held with a named
data owner rather than voted on.

Finding: the first run produced 13,417,503 candidate pairs and 0.8% inventory accuracy against a
naive baseline of 15.0%. The second blocking pass (manufacturer + soundex of the first
description word) was documented as a fallback for corrupted digit cores but implemented as an
unconditional union; with 8 manufacturers and a short noun list, its blocks were enormous.
Restricting it to records with no extractable digits gave 124,602 pairs, 86.4% inventory
accuracy and 199 of 200 obsolete materials caught. The cost: only 37 of 300 seeded duplicates
are caught, because 251 of the 300 have digit cores corrupted by the forced transpositions and
never share a block, even though `score_pair` alone would match 284 of 300
(`tests/test_spareparts.py` pins both numbers). A bounded edit-distance block key on the digit
string is the identified next step; it was not implemented.

Results (`docs/spareparts_benchmark_output.txt`): inventory accuracy 15.0% naive vs 86.4%
resolved (strict: every record of a material in exactly one cluster with nothing else);
16,574 clusters for 14,582 materials present; 37 of 300 seeded duplicates; 199 of 200 obsolete
materials, 0 of 300 negative controls flagged; 0 silent merges across 16,574 held records.

## 9. Measured results and where they come from

Deterministic counts reproduce exactly with `scripts/reproduce.sh`; the same counts came out on
Windows 11 with Python 3.12 and pandas 3.0.5 and on WSL2 Ubuntu with Python 3.10 and pandas
2.3.3 (the facility numbers before the street-name fix also matched the committed output from
the original Windows run). Timings are wall clock on the shared desktop above.

| what | value | file |
|---|---|---|
| facility precision / recall, 200,000 records | 99.98% / 99.71% | `docs/entity_resolution_benchmark_output.txt` |
| candidate pairs, reduction vs all pairs | 1,584,777, 12,620x | same |
| false negatives with a city-style utility name | 1,177 of 1,181 | same |
| street-name fix: false positives | 1,063 -> 64 | `docs/street_name_feature_check_output.txt` |
| Spark vs Python at 200,000 records | identical pairs, scores, clusters, metrics | `docs/spark_parity_full_output.txt` |
| Spark vs Python at 12,000 records | identical | `docs/spark_parity_3000_output.txt` |
| schema drift | 31 / 31 caught, 0 / 20 false holds | `docs/schema_drift_benchmark_output.txt` |
| governance sample | 100% lineage, 0 PII leaks, 30 / 30 gates, 0 / 20 false holds | `docs/governance_benchmark_output.txt` |
| Airflow scenarios | 7 runs, branch and failure states as designed | `docs/airflow_dag_runs_output.txt` |
| person precision / recall | 70.89% / 51.67% | `docs/person_resolution_benchmark_output.txt` |
| person drift, PII | 31 / 31, 0 / 20; 0 leaks in 87,945 records | `docs/person_drift_and_governance_benchmark_output.txt` |
| material inventory accuracy, duplicates, obsolete | 86.4%, 37 / 300, 199 / 200 | `docs/spareparts_benchmark_output.txt` |
| tests | 288 passed (core, Spark and Airflow tests in one run) | `docs/test_output.txt` |

## 10. Scope

- All data is synthetic, generated deterministically from fixed seeds. No real facility,
  person, part or company appears anywhere.
- The scorers are hand-weighted rules, not models trained on labeled pairs. Weights were chosen
  by inspection.
- Blocking is checked against an exhaustive oracle on small samples only; at full scale that
  cost is exactly what blocking avoids.
- Spark runs in local mode on one machine. Nothing here has run on a cluster, and at 200,000
  records a single process is about as fast. The value demonstrated is a second execution path
  that is provably identical, not a speedup.
- The Airflow DAG is exercised with `dag.test()` and `airflow dags test` (no scheduler, SQLite
  metadata DB). It has not run under a scheduler with a real executor, retries or sensors.
- `sql/schema.sql` documents a PostgreSQL target schema; nothing connects to PostgreSQL.
- Gate thresholds (14-day freshness, 10% stale rows, 95% completeness) are stated choices, not
  derived from a real data contract. The referential-integrity gate checks city against state
  only, not zip.
- The governance benchmark runs on a 12,000-record sample; the DAG at 8,000 records per run.
- Person profile: held-value disagreement compares masked strings, so the same phone number in
  two formats reads as a disagreement (deliberately fail-closed, tested).
