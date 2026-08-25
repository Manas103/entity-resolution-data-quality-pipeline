"""Publish gates: freshness, completeness, and referential integrity.

This is a second, independent quarantine layer from `drift.py`. Schema
drift asks "does this batch still look like the contract says it should
look" (right columns, right types, right unit). These three gates ask a
different question, "given a batch that does satisfy the contract, is it
still safe to publish": is the data current, is it complete enough to be
useful, and does it not contradict itself against a reference table. A
batch can pass schema-drift checking and still fail a publish gate (a
batch with all the right columns and types can still be three weeks
stale, or missing half its zip codes, or claim a Texas facility sits in
a Massachusetts city), which is exactly why this is a separate layer
rather than a fourth drift category bolted onto `drift.py`.

A batch is blocked from publish the moment any one gate fires; the report
lists every violation found, not just the first, the same convention
`drift.py` uses.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from erdq import reference as ref

FRESHNESS = "freshness"
COMPLETENESS = "completeness"
REFERENTIAL_INTEGRITY = "referential_integrity"

# a batch is stale if more than this fraction of its rows have not been
# updated within FRESHNESS_SLA_DAYS of the as-of date
FRESHNESS_SLA_DAYS = 14
FRESHNESS_STALE_ROW_FRACTION = 0.10

# a batch is incomplete if any required column's non-null rate falls
# below this threshold
COMPLETENESS_REQUIRED_COLUMNS = [
    "facility_id", "facility_name", "street_address", "city", "state",
    "storage_capacity", "max_payload",
]
COMPLETENESS_THRESHOLD = 0.95

# reverse lookup: city (lowercased) -> the set of states reference.py
# declares it belongs to. Built once at import time from the same table
# sources.py used to generate every city/state pair in the first place, so
# a referential-integrity check here can never disagree with the
# generator about what a legal city/state pair is.
_CITY_TO_STATES: dict[str, set[str]] = {}
for _state, _cities in ref.CITIES_BY_STATE.items():
    for _city in _cities:
        _CITY_TO_STATES.setdefault(_city.lower(), set()).add(_state)


@dataclass
class GateViolation:
    gate: str
    column: str
    detail: str


@dataclass
class GateReport:
    source_system: str
    row_count: int
    blocked: bool
    violations: list = field(default_factory=list)

    def categories(self) -> set:
        return {v.gate for v in self.violations}

    def summary(self) -> str:
        if not self.blocked:
            return f"{self.source_system}: published ({self.row_count} rows)"
        cats = ", ".join(sorted(self.categories()))
        return f"{self.source_system}: BLOCKED ({self.row_count} rows, {len(self.violations)} violation(s): {cats})"


def check_freshness(df: pd.DataFrame, as_of: date, sla_days: int = FRESHNESS_SLA_DAYS) -> list:
    if "source_updated_at" not in df.columns or df.empty:
        return []
    ages = df["source_updated_at"].apply(lambda d: (as_of - d).days if pd.notna(d) else None)
    stale = ages.apply(lambda a: a is not None and a > sla_days)
    stale_fraction = stale.mean() if len(df) else 0.0
    if stale_fraction > FRESHNESS_STALE_ROW_FRACTION:
        return [
            GateViolation(
                FRESHNESS,
                "source_updated_at",
                f"{stale.sum()}/{len(df)} rows ({stale_fraction * 100:.1f}%) older than "
                f"{sla_days} days as of {as_of.isoformat()}, exceeds the "
                f"{FRESHNESS_STALE_ROW_FRACTION * 100:.0f}% stale-row tolerance",
            )
        ]
    return []


def check_completeness(
    df: pd.DataFrame,
    required_columns: list = COMPLETENESS_REQUIRED_COLUMNS,
    threshold: float = COMPLETENESS_THRESHOLD,
) -> list:
    violations = []
    if df.empty:
        return violations
    for col in required_columns:
        if col not in df.columns:
            continue  # a missing column is drift.py's job to catch, not this gate's
        non_null = df[col].apply(lambda v: pd.notna(v) and str(v).strip() != "")
        rate = non_null.mean()
        if rate < threshold:
            violations.append(
                GateViolation(
                    COMPLETENESS,
                    col,
                    f"{non_null.sum()}/{len(df)} rows populated ({rate * 100:.1f}%), "
                    f"below the {threshold * 100:.0f}% completeness threshold",
                )
            )
    return violations


def check_referential_integrity(df: pd.DataFrame) -> list:
    violations = []
    if df.empty or "city" not in df.columns or "state" not in df.columns:
        return violations
    bad = 0
    examples = []
    for city, state in zip(df["city"], df["state"]):
        if not city or not state:
            continue
        allowed_states = _CITY_TO_STATES.get(str(city).lower())
        if allowed_states is not None and state not in allowed_states:
            bad += 1
            if len(examples) < 3:
                examples.append(f"{city!r} declared state {state!r}, reference table says {sorted(allowed_states)}")
    if bad:
        violations.append(
            GateViolation(
                REFERENTIAL_INTEGRITY,
                "city/state",
                f"{bad}/{len(df)} rows have a city not valid for their declared state; e.g. " + "; ".join(examples),
            )
        )
    return violations


def check_batch(df: pd.DataFrame, source_system: str, as_of: date) -> GateReport:
    violations = (
        check_freshness(df, as_of)
        + check_completeness(df)
        + check_referential_integrity(df)
    )
    return GateReport(
        source_system=source_system,
        row_count=len(df),
        blocked=bool(violations),
        violations=violations,
    )


def route_batches(named_batches: list, as_of: date) -> dict:
    """Same shape and same invariant as drift.route_batches: every row is
    accounted for, total_in always equals total_out."""
    published_frames = []
    blocked = []
    reports = []

    for source_system, df in named_batches:
        report = check_batch(df, source_system, as_of)
        reports.append(report)
        if report.blocked:
            blocked.append((source_system, df, report))
        else:
            published_frames.append(df)

    published = pd.concat(published_frames, ignore_index=True) if published_frames else pd.DataFrame()
    total_in = sum(len(df) for _, df in named_batches)
    total_out = len(published) + sum(len(df) for _, df, _ in blocked)
    if total_in != total_out:
        raise AssertionError(f"gate routing lost rows: {total_in} in, {total_out} out")

    return {
        "published": published,
        "blocked": blocked,
        "reports": reports,
        "total_in": total_in,
        "total_out": total_out,
    }
