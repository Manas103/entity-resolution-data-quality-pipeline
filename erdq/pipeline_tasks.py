"""The batch pipeline as plain functions over a run directory.

Each function is one orchestrated step: it reads what the previous step
wrote under `run_dir`, writes its own outputs there, and returns a small
JSON-serializable summary. The Airflow DAG in dags/ wraps these one-to-one
and decides branching and failure from the summaries; nothing here imports
Airflow, so the same steps run (and are unit-tested) without it.

    ingest -> check_drift -> resolve -> check_gates -> publish

Directory layout under run_dir:

    landing/<source>.parquet      raw batches as they arrived
    staged/<source>.parquet       batches that passed the schema contract
    quarantine/<source>.parquet   batches that did not, plus report.json
    resolved/clusters.parquet     record_id -> cluster_id, metrics.json
    gates/report.json             publish-gate verdict and its evidence
    gates/entities.jsonl          governed entities waiting for the verdict
    published/entities.jsonl      only written when every gate passed

Failure injection (for demonstrating and testing the branches) is applied
at ingest, so it looks to every later step exactly like bad upstream data.
"""

from __future__ import annotations

import json
import random
import shutil
from dataclasses import asdict
from pathlib import Path

import duckdb
import pandas as pd

from erdq import drift, gates
from erdq import reference as ref
from erdq.blocking import add_blocking_keys, generate_candidate_pairs
from erdq.contacts import AS_OF, attach_freshness, generate_contacts
from erdq.drift_scenarios import _rename, _retype, _swap_unit
from erdq.evaluate import cluster_precision_recall
from erdq.gate_scenarios import _make_incomplete, _make_ref_violation, _make_stale
from erdq.generator import generate_sample_dataset
from erdq.matcher import canonical_clusters, cluster_records, score_candidate_pairs
from erdq.pii import is_direct_identifier
from erdq.publish import OUTPUT_COLUMNS, build_published_entity, lineage_coverage

# name -> (source it hits, transform). One source per injection so the
# other batches keep flowing, which is what makes the branch visible.
DRIFT_INJECTIONS = {
    "none": None,
    "renamed_column": ("erp", lambda df: _rename(df, "zip5", "postal_code")),
    "changed_type": ("utility", lambda df: _retype(df, "storage_capacity", "to_string")),
    "unit_swap": ("wms", lambda df: _swap_unit(df, "storage_capacity", "sqft_to_sqm")),
    "every_source": ("*", lambda df: _rename(df, "facility_name", "site_name")),
}

GATE_INJECTIONS = {
    "none": None,
    "stale": ("insurance", lambda df, seed: _make_stale(df, "insurance", seed)),
    "incomplete": ("wms", lambda df, seed: _make_incomplete(df, "facility_name", random.Random(seed))),
    "referential_integrity": ("erp", lambda df, seed: _make_ref_violation(df, random.Random(seed))),
}


def _dirs(run_dir: str | Path) -> dict[str, Path]:
    root = Path(run_dir)
    return {name: root / name for name in ("landing", "staged", "quarantine", "resolved", "gates", "published")}


def _read_batches(folder: Path) -> list[tuple[str, pd.DataFrame]]:
    return [(p.stem, pd.read_parquet(p)) for p in sorted(folder.glob("*.parquet"))]


def ingest(run_dir: str | Path, n_entities: int, seed: int,
           inject_drift: str = "none", inject_gate_failure: str = "none") -> dict:
    """Generates one batch per source system and lands it as parquet."""
    if inject_drift not in DRIFT_INJECTIONS:
        raise ValueError(f"unknown drift injection {inject_drift!r}; one of {sorted(DRIFT_INJECTIONS)}")
    if inject_gate_failure not in GATE_INJECTIONS:
        raise ValueError(f"unknown gate injection {inject_gate_failure!r}; one of {sorted(GATE_INJECTIONS)}")
    d = _dirs(run_dir)
    if d["landing"].parent.exists():
        shutil.rmtree(d["landing"].parent)
    d["landing"].mkdir(parents=True)

    _, records = generate_sample_dataset(n_entities, seed=seed)
    drift_rule = DRIFT_INJECTIONS[inject_drift]
    gate_rule = GATE_INJECTIONS[inject_gate_failure]
    landed = {}
    for source in ref.SOURCE_SYSTEMS:
        batch = records[records["source_system"] == source].reset_index(drop=True)
        batch = attach_freshness(batch, source, seed)
        if gate_rule and gate_rule[0] == source:
            batch = gate_rule[1](batch, seed)
        if drift_rule and drift_rule[0] in (source, "*"):
            batch = drift_rule[1](batch)
        batch.to_parquet(d["landing"] / f"{source}.parquet", index=False)
        landed[source] = len(batch)
    return {"run_dir": str(run_dir), "landed": landed, "rows": sum(landed.values()),
            "inject_drift": inject_drift, "inject_gate_failure": inject_gate_failure}


def check_drift(run_dir: str | Path) -> dict:
    """Schema-contract check per batch; clean batches to staged/, the rest to quarantine/."""
    d = _dirs(run_dir)
    for key in ("staged", "quarantine"):
        d[key].mkdir(parents=True, exist_ok=True)
    batches = _read_batches(d["landing"])
    routed = drift.route_batches(batches)  # raises if any row goes missing
    by_source = {s: r for (s, _), r in zip(batches, routed["reports"])}
    clean, quarantined = [], []
    for source, df in batches:
        report = by_source[source]
        if report.quarantined:
            df.to_parquet(d["quarantine"] / f"{source}.parquet", index=False)
            quarantined.append(source)
        else:
            df.to_parquet(d["staged"] / f"{source}.parquet", index=False)
            clean.append(source)
    summary = {
        "clean": clean,
        "quarantined": quarantined,
        "total_in": routed["total_in"],
        "total_out": routed["total_out"],
        "reports": {s: {"quarantined": r.quarantined, "summary": r.summary(),
                        "violations": [asdict(v) for v in r.violations]} for s, r in by_source.items()},
    }
    (d["quarantine"] / "report.json").write_text(json.dumps(summary, indent=2))
    return summary


def resolve(run_dir: str | Path, engine: str = "python", spark_master: str = "local[4]",
            spark_driver_memory: str = "4g") -> dict:
    """Entity resolution over every staged batch, with either execution path."""
    d = _dirs(run_dir)
    d["resolved"].mkdir(parents=True, exist_ok=True)
    batches = _read_batches(d["staged"])
    if not batches:
        raise RuntimeError("no staged batches to resolve")
    records = pd.concat([df for _, df in batches], ignore_index=True)
    ids = records["record_id"].tolist()
    if engine == "python":
        con = duckdb.connect()
        pairs = generate_candidate_pairs(add_blocking_keys(records), con=con)
        con.close()
        scored = score_candidate_pairs(records, pairs)
        cluster_map = cluster_records(ids, scored)
        n_pairs = len(pairs)
    elif engine == "spark":
        from erdq import spark_pipeline as sp

        spark = sp.get_spark("erdq-airflow", master=spark_master, driver_memory=spark_driver_memory)
        try:
            out = sp.resolve(spark, records)
        finally:
            spark.stop()
        cluster_map, n_pairs = out["cluster_map"], out["n_candidate_pairs"]
    else:
        raise ValueError(f"unknown engine {engine!r}")

    canon = canonical_clusters(cluster_map)
    clusters = pd.DataFrame({"record_id": ids, "cluster_id": [canon[r] for r in ids]})
    clusters.to_parquet(d["resolved"] / "clusters.parquet", index=False)
    m = cluster_precision_recall(records["entity_id"], clusters["cluster_id"])
    metrics = {
        "engine": engine,
        "records": len(records),
        "sources": [s for s, _ in batches],
        "candidate_pairs": int(n_pairs),
        "clusters": int(clusters["cluster_id"].nunique()),
        "precision": m["precision"],
        "recall": m["recall"],
    }
    (d["resolved"] / "metrics.json").write_text(json.dumps(metrics, indent=2))
    return metrics


def _entity_to_json(entity) -> dict:
    return {
        "cluster_id": entity.cluster_id,
        "values": entity.values,
        "lineage": {c: [asdict(r) for r in refs] for c, refs in entity.lineage.items()},
        "member_record_ids": entity.member_record_ids,
    }


def check_gates(run_dir: str | Path, seed: int) -> dict:
    """Publish gates over the inputs and the governed output.

    Input gates (freshness, completeness, referential integrity) run per
    staged batch; output gates require 100% lineage coverage on every
    populated column and zero raw contact strings in the published values
    or lineage. All-or-nothing: one failing gate blocks the whole publish,
    because every resolved entity may draw on every input batch.
    """
    d = _dirs(run_dir)
    d["gates"].mkdir(parents=True, exist_ok=True)
    batches = _read_batches(d["staged"])
    batch_reports = {s: gates.check_batch(df, s, AS_OF) for s, df in batches}

    records = pd.concat([df for _, df in batches], ignore_index=True)
    clusters = pd.read_parquet(d["resolved"] / "clusters.parquet")
    contacts = generate_contacts(records[["record_id", "source_system"]], seed=seed)
    contacts_by_id = contacts.set_index("record_id").to_dict("index")
    rows = records.drop(columns=["source_updated_at"]).to_dict("records")
    row_by_id = {r["record_id"]: r for r in rows}
    members: dict[str, list[dict]] = {}
    for rid, cid in zip(clusters["record_id"], clusters["cluster_id"]):
        members.setdefault(cid, []).append(row_by_id[rid])
    entities = [build_published_entity(cid, m, contacts_by_id) for cid, m in members.items()]

    coverage = lineage_coverage(entities)
    lineage_ok = all(
        c["coverage_pct"] == 100.0 for c in coverage["per_column"].values() if c["with_value"] > 0
    )
    # exact-match scan: every string leaf of every entity's values and
    # lineage against every raw contact string in the input
    raw = {str(c[k]) for c in contacts_by_id.values() for k in ("contact_name", "contact_email", "contact_phone")}
    leaks = 0
    for e in entities:
        payload = _entity_to_json(e)
        leaves = [str(v) for v in payload["values"].values() if v is not None]
        leaves += [str(x) for refs in payload["lineage"].values() for r in refs for x in r.values()]
        leaks += sum(1 for leaf in leaves if leaf in raw)

    with open(d["gates"] / "entities.jsonl", "w", encoding="utf-8") as fh:
        for e in entities:
            fh.write(json.dumps(_entity_to_json(e), default=str) + "\n")

    blocked = sorted(s for s, r in batch_reports.items() if r.blocked)
    report = {
        "passed": not blocked and lineage_ok and leaks == 0,
        "blocked_batches": blocked,
        "batch_reports": {s: {"blocked": r.blocked, "summary": r.summary(),
                              "violations": [asdict(v) for v in r.violations]} for s, r in batch_reports.items()},
        "entities": len(entities),
        "lineage_complete": lineage_ok,
        "pii_leaks": leaks,
        "direct_identifier_columns_masked": [c for c in ("contact_name", "contact_email", "contact_phone") if is_direct_identifier(c)],
    }
    (d["gates"] / "report.json").write_text(json.dumps(report, indent=2))
    return {k: report[k] for k in ("passed", "blocked_batches", "entities", "lineage_complete", "pii_leaks")}


def publish(run_dir: str | Path) -> dict:
    """Promotes the gated entities. Refuses unless the gate report passed."""
    d = _dirs(run_dir)
    report = json.loads((d["gates"] / "report.json").read_text())
    if not report["passed"]:
        raise RuntimeError("publish called on a run whose gates did not pass")
    d["published"].mkdir(parents=True, exist_ok=True)
    shutil.copyfile(d["gates"] / "entities.jsonl", d["published"] / "entities.jsonl")
    n = sum(1 for _ in open(d["published"] / "entities.jsonl", encoding="utf-8"))
    manifest = {"entities": n, "columns": OUTPUT_COLUMNS}
    (d["published"] / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest
