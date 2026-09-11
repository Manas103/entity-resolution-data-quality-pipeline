"""Schema-drift quarantine for the four offender platform feeds, the
person-side analog of erdq/drift.py.

Reuses erdq.drift's category constants, DriftViolation and DriftReport
dataclasses directly (they carry nothing facility-specific: a category
string, a column name, a detail string, a source_system, a row count) and
its two dtype-checking helpers (_is_string_like, _is_float_like), which are
generic pandas-dtype predicates. Only column-presence checking and the
unit-swap check are reimplemented, because they compare against a
different contract (erdq.offender_schema_contract) and a different
convention table (DECLARED_AGE_UNIT / CANONICAL_AGE_RANGES).
"""

from __future__ import annotations

import pandas as pd

from erdq.drift import (
    CHANGED_TYPE,
    RENAMED_COLUMN,
    UNIT_SWAP,
    DriftReport,
    DriftViolation,
    _is_float_like,
    _is_string_like,
)
from erdq.offender_schema_contract import CANONICAL_AGE_RANGES, CONTRACT_COLUMNS, DECLARED_AGE_UNIT

_TYPE_CHECKERS = {"string": _is_string_like, "float": _is_float_like}


def _check_columns(df: pd.DataFrame) -> list[DriftViolation]:
    missing = set(CONTRACT_COLUMNS) - set(df.columns)
    return [
        DriftViolation(RENAMED_COLUMN, col, f"expected column '{col}' is not present in the batch")
        for col in sorted(missing)
    ]


def _check_types(df: pd.DataFrame) -> list[DriftViolation]:
    violations = []
    for col, expected_type in CONTRACT_COLUMNS.items():
        if col not in df.columns:
            continue
        checker = _TYPE_CHECKERS[expected_type]
        if not checker(df[col]):
            violations.append(
                DriftViolation(
                    CHANGED_TYPE, col, f"expected a {expected_type}-like dtype, got {df[col].dtype}"
                )
            )
    return violations


def _check_units(df: pd.DataFrame, source_system: str) -> list[DriftViolation]:
    violations = []
    unit = DECLARED_AGE_UNIT.get(source_system)
    if unit is None or "reported_age" not in df.columns or not _is_float_like(df["reported_age"]):
        return violations
    series = pd.to_numeric(df["reported_age"], errors="coerce").dropna()
    if series.empty:
        return violations
    median = float(series.median())
    lo, hi = CANONICAL_AGE_RANGES["reported_age"][unit]
    if lo <= median <= hi:
        return violations
    other_units = [u for u in CANONICAL_AGE_RANGES["reported_age"] if u != unit]
    matched_other = next(
        (u for u in other_units if CANONICAL_AGE_RANGES["reported_age"][u][0] <= median <= CANONICAL_AGE_RANGES["reported_age"][u][1]),
        None,
    )
    if matched_other is not None:
        detail = f"declared unit '{unit}' but median {median:.2f} matches the '{matched_other}' scale (silent unit swap)"
    else:
        detail = f"declared unit '{unit}' but median {median:.2f} matches no known scale for reported_age"
    violations.append(DriftViolation(UNIT_SWAP, "reported_age", detail))
    return violations


def check_batch(df: pd.DataFrame, source_system: str) -> DriftReport:
    violations = _check_columns(df) + _check_types(df) + _check_units(df, source_system)
    return DriftReport(
        source_system=source_system,
        row_count=len(df),
        quarantined=bool(violations),
        violations=violations,
    )


def route_batches(named_batches: list[tuple[str, pd.DataFrame]]) -> dict:
    """Same shape and invariant as erdq.drift.route_batches: every batch is
    checked exactly once, total_in always equals total_out."""
    stored_frames: list[pd.DataFrame] = []
    quarantined: list[tuple[str, pd.DataFrame, DriftReport]] = []
    reports: list[DriftReport] = []

    for source_system, df in named_batches:
        report = check_batch(df, source_system)
        reports.append(report)
        if report.quarantined:
            quarantined.append((source_system, df, report))
        else:
            stored_frames.append(df)

    stored = pd.concat(stored_frames, ignore_index=True) if stored_frames else pd.DataFrame(columns=list(CONTRACT_COLUMNS))
    total_in = sum(len(df) for _, df in named_batches)
    total_out = len(stored) + sum(len(df) for _, df, _ in quarantined)
    if total_in != total_out:
        raise AssertionError(f"offender batch routing lost rows: {total_in} in, {total_out} out")

    return {
        "stored": stored,
        "quarantined": quarantined,
        "reports": reports,
        "total_in": total_in,
        "total_out": total_out,
    }
