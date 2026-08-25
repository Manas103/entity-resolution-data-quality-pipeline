#!/usr/bin/env python
"""Measures the governance layer built on top of entity resolution:
per-column lineage coverage, PII masking (with a leak scan), and the
freshness/completeness/referential-integrity publish gates.

    python scripts/run_governance_benchmark.py

Stages:
  1. run the entity-resolution pipeline (identical code path to
     run_entity_resolution_benchmark.py, same blocking/scoring/clustering
     functions) over a GOVERNANCE_N_ENTITIES-entity sample, to get real
     resolved clusters to publish from. This is deliberately a sample, not
     the full 200,000-record/50,000-entity run: this script's own cost is
     dominated by pure-Python per-record work (contact generation, lineage
     construction) downstream of matching, which does not need the full
     scale to measure honestly, and the 200,000/50,000 entity-resolution
     numbers themselves are already measured and unchanged, in
     entity_resolution_benchmark_output.txt.
  2. generate a synthetic contact for every record in the sample
  3. build one PublishedEntity per resolved cluster, with lineage and PII
     masking, and measure lineage coverage across every output column
  4. scan every published (masked) value plus every serialized lineage
     entry for the raw, unmasked contact strings, and report 0 leaks
  5. run all 30 seeded publish-gate violation scenarios plus 20 clean
     batches through gates.route_batches and report the catch / false-
     hold rate (these run on their own fixed 400-row scenario batches,
     independent of the sample size above)
"""

from __future__ import annotations

import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb
import pandas as pd

from erdq.blocking import add_blocking_keys, generate_candidate_pairs
from erdq.contacts import AS_OF, generate_contacts
from erdq.entities import generate_entities
from erdq.gate_scenarios import build_clean_gate_scenarios, build_gate_scenarios
from erdq.gates import route_batches
from erdq.matcher import cluster_records, score_candidate_pairs
from erdq.pii import PII_TAXONOMY, is_direct_identifier
from erdq.publish import OUTPUT_COLUMNS, build_published_entity, lineage_coverage
from erdq.sources import BUILDERS

SEED = 20260401
GOVERNANCE_N_ENTITIES = 3_000
# same per-entity multiplicity ratio as the full 50,000-entity / 200,000-
# record dataset (erdq.reference.SOURCE_RECORD_COUNTS is 70k/60k/40k/30k
# against 50k entities, i.e. 1.4/1.2/0.8/0.6 records per entity per source)
_RECORDS_PER_ENTITY = {"wms": 1.4, "erp": 1.2, "utility": 0.8, "insurance": 0.6}


def generate_sample_dataset(n_entities: int, seed: int):
    """Same construction as erdq.generator.generate_dataset, parameterized
    to a smaller entity count so this script's own downstream stages run
    fast; uses the identical entity generator and per-source builders."""
    entities = generate_entities(n_entities, seed=seed)
    frames = []
    for i, source in enumerate(["wms", "erp", "utility", "insurance"]):
        n = int(round(n_entities * _RECORDS_PER_ENTITY[source]))
        source_rng = random.Random(seed * 1000 + i)
        df = BUILDERS[source](entities, n, source_rng)
        df.insert(0, "source_system", source)
        frames.append(df)
    records = pd.concat(frames, ignore_index=True)
    records.insert(0, "record_id", [f"REC-{i:07d}" for i in range(len(records))])
    return entities, records


def resolve_entities():
    entities, records = generate_sample_dataset(GOVERNANCE_N_ENTITIES, seed=SEED)
    records_with_keys = add_blocking_keys(records)
    con = duckdb.connect()
    candidate_pairs = generate_candidate_pairs(records_with_keys, con=con)
    con.close()
    scored = score_candidate_pairs(records, candidate_pairs)
    cluster_map = cluster_records(records["record_id"].tolist(), scored)
    return entities, records, cluster_map


def main() -> None:
    t0 = time.perf_counter()
    print("=== stage 1: entity resolution (reused pipeline) ===")
    entities, records, cluster_map = resolve_entities()
    t1 = time.perf_counter()
    n_clusters = len(set(cluster_map.values()))
    print(f"{len(records):,} records resolved into {n_clusters:,} clusters in {t1 - t0:.2f}s")

    print("\n=== stage 2: synthetic contact generation ===")
    t2 = time.perf_counter()
    contacts = generate_contacts(records[["record_id", "source_system"]], seed=SEED)
    contacts_by_record_id = contacts.set_index("record_id").to_dict("index")
    t3 = time.perf_counter()
    print(f"generated {len(contacts):,} synthetic contacts in {t3 - t2:.2f}s")

    print("\n=== stage 3: publish + lineage ===", flush=True)
    t4 = time.perf_counter()
    # one bulk to_dict pass (not 200,000 individual .loc lookups, which is
    # the pandas anti-pattern that made the first attempt at this stage
    # too slow to finish: a single-row .loc call re-resolves the index
    # every time, so 200,000 of them is effectively O(n) work repeated
    # 200,000 times instead of once)
    all_rows = records.to_dict("records")
    row_by_record_id = {row["record_id"]: row for row in all_rows}
    records_by_cluster: dict[str, list[dict]] = {}
    for record_id, cluster_id in cluster_map.items():
        records_by_cluster.setdefault(cluster_id, []).append(row_by_record_id[record_id])

    published = [
        build_published_entity(cluster_id, members, contacts_by_record_id)
        for cluster_id, members in records_by_cluster.items()
    ]
    t5 = time.perf_counter()
    print(f"published {len(published):,} governed entities in {t5 - t4:.2f}s")

    coverage = lineage_coverage(published)
    print(f"\nlineage coverage (fraction of populated output columns with a source-field reference):")
    all_100 = True
    for col in OUTPUT_COLUMNS:
        stats = coverage["per_column"][col]
        print(
            f"  {col:32s} with_value={stats['with_value']:>7,}  "
            f"with_lineage={stats['with_lineage']:>7,}  coverage={stats['coverage_pct']:.4f}%"
        )
        if stats["with_value"] > 0 and stats["coverage_pct"] != 100.0:
            all_100 = False
    print(f"\nOVERALL: every populated output column carries lineage: {all_100}")

    print("\n=== stage 4: PII masking + leak scan ===")
    direct_id_columns = [c for c in PII_TAXONOMY if is_direct_identifier(c)]
    raw_values = set()
    for c in contacts_by_record_id.values():
        for col in ("contact_name", "contact_email", "contact_phone"):
            raw_values.add(str(c[col]))

    leaks = 0
    leak_examples = []
    for entity in published:
        for col in ("resolved_contact_name", "resolved_contact_email", "resolved_contact_phone"):
            val = entity.values.get(col)
            if val is None:
                continue
            if str(val) in raw_values:
                leaks += 1
                if len(leak_examples) < 3:
                    leak_examples.append((entity.cluster_id, col, val))
        # lineage entries never carry the raw value, only record_id references;
        # scan the serialized lineage text anyway, defensively
        lineage_text = str(entity.lineage)
        for raw in raw_values:
            if raw and raw in lineage_text:
                leaks += 1
                if len(leak_examples) < 3:
                    leak_examples.append((entity.cluster_id, "lineage", raw))

    print(f"published entities scanned: {len(published):,}")
    print(f"direct-identifier columns in the taxonomy: {direct_id_columns}")
    print(f"PII LEAKS FOUND: {leaks}")
    if leak_examples:
        print(f"examples: {leak_examples}")

    print("\n=== stage 5: publish gates (30 seeded violations + 20 clean batches) ===")
    gate_scenarios = build_gate_scenarios()
    clean_scenarios = build_clean_gate_scenarios()

    caught = 0
    for s in gate_scenarios:
        result = route_batches([(s.source_system, s.df)], AS_OF)
        report = result["reports"][0]
        if report.blocked and s.category in report.categories():
            caught += 1
        else:
            print(f"  MISS: {s.name} (category {s.category}) -> blocked={report.blocked} categories={report.categories()}")

    false_holds = 0
    for s in clean_scenarios:
        result = route_batches([(s.source_system, s.df)], AS_OF)
        report = result["reports"][0]
        if report.blocked:
            false_holds += 1
            print(f"  FALSE HOLD: {s.name} -> {report.summary()}")

    print(f"\nseeded gate violations caught: {caught} / {len(gate_scenarios)}")
    print(f"clean batches falsely held: {false_holds} / {len(clean_scenarios)}")

    by_category: dict[str, int] = {}
    for s in gate_scenarios:
        result = route_batches([(s.source_system, s.df)], AS_OF)
        report = result["reports"][0]
        if report.blocked and s.category in report.categories():
            by_category[s.category] = by_category.get(s.category, 0) + 1
    print(f"caught by category: {by_category}")

    total_t = time.perf_counter() - t0
    print(f"\ntotal wall time: {total_t:.2f}s")


if __name__ == "__main__":
    main()
