"""Schema-drift quarantine: checks an incoming batch against the contract
in `schema_contract.py` before it is allowed to reach the store.

Three drift categories are detected, matching the three ways the four
source feeds in this portfolio project are known to break in practice:

1. renamed_column -- a contract column is missing from the batch (renamed
   upstream, or dropped).
2. changed_type -- a contract column is present but its dtype no longer
   satisfies the contract's logical type (a numeric field arrives as text,
   a text field arrives as a categorical or integer code).
3. unit_swap -- a numeric column is present with the right dtype, but its
   median value sits in the plausible range for the *other* candidate unit
   instead of the one the contract declares for that source, which is what
   a silent unit swap (a feed switching sqft to sqm, or lbs to kg, without
   announcing it) looks like from the outside.

Detection is intentionally conservative: it never inspects individual rows
for the unit check, only the batch median, because a handful of legitimate
outliers should not quarantine an otherwise-clean batch. A batch is
quarantined the moment any one violation of any category is found; the
report lists every violation found, not just the first.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from erdq.schema_contract import CANONICAL_RANGES, CONTRACT_COLUMNS, DECLARED_UNITS

RENAMED_COLUMN = "renamed_column"
CHANGED_TYPE = "changed_type"
UNIT_SWAP = "unit_swap"


def _is_string_like(series: pd.Series) -> bool:
    # is_string_dtype also returns True for a categorical dtype whose
    # categories happen to be strings; a categorical is a real type change
    # (different storage, different downstream handling) so it must not be
    # accepted as satisfying a "string" contract column.
    if isinstance(series.dtype, pd.CategoricalDtype):
        return False
    return pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)


def _is_float_like(series: pd.Series) -> bool:
    return pd.api.types.is_float_dtype(series) or pd.api.types.is_integer_dtype(series)


_TYPE_CHECKERS = {
    "string": _is_string_like,
    "float": _is_float_like,
}


@dataclass
class DriftViolation:
    category: str
    column: str
    detail: str


@dataclass
class DriftReport:
    source_system: str
    row_count: int
    quarantined: bool
    violations: list[DriftViolation] = field(default_factory=list)

    def categories(self) -> set[str]:
        return {v.category for v in self.violations}

    def summary(self) -> str:
        if not self.quarantined:
            return f"{self.source_system}: clean ({self.row_count} rows)"
        cats = ", ".join(sorted(self.categories()))
        return f"{self.source_system}: QUARANTINED ({self.row_count} rows, {len(self.violations)} violation(s): {cats})"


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
            continue  # already reported as a renamed/missing column
        checker = _TYPE_CHECKERS[expected_type]
        if not checker(df[col]):
            violations.append(
                DriftViolation(
                    CHANGED_TYPE,
                    col,
                    f"expected a {expected_type}-like dtype, got {df[col].dtype}",
                )
            )
    return violations


def _check_units(df: pd.DataFrame, source_system: str) -> list[DriftViolation]:
    violations = []
    declared = DECLARED_UNITS.get(source_system, {})
    for field_name, unit in declared.items():
        col = field_name
        if col not in df.columns or not _is_float_like(df[col]):
            continue  # a missing/mistyped column is already reported above
        series = pd.to_numeric(df[col], errors="coerce").dropna()
        if series.empty:
            continue
        median = float(series.median())
        lo, hi = CANONICAL_RANGES[field_name][unit]
        if lo <= median <= hi:
            continue
        other_units = [u for u in CANONICAL_RANGES[field_name] if u != unit]
        matched_other = next(
            (u for u in other_units if CANONICAL_RANGES[field_name][u][0] <= median <= CANONICAL_RANGES[field_name][u][1]),
            None,
        )
        if matched_other is not None:
            violations.append(
                DriftViolation(
                    UNIT_SWAP,
                    col,
                    f"declared unit '{unit}' but median {median:.2f} matches the '{matched_other}' scale (silent unit swap)",
                )
            )
        else:
            violations.append(
                DriftViolation(
                    UNIT_SWAP,
                    col,
                    f"declared unit '{unit}' but median {median:.2f} matches no known scale for this field",
                )
            )
    return violations


def check_batch(df: pd.DataFrame, source_system: str) -> DriftReport:
    """Checks one batch against the schema contract for `source_system`.

    Returns a DriftReport; the batch is quarantined iff any violation of
    any category was found.
    """
    violations = _check_columns(df) + _check_types(df) + _check_units(df, source_system)
    return DriftReport(
        source_system=source_system,
        row_count=len(df),
        quarantined=bool(violations),
        violations=violations,
    )


def route_batches(named_batches: list[tuple[str, pd.DataFrame]]) -> dict:
    """Routes a list of (source_system, batch) pairs to store or quarantine.

    This is the invariant boundary: every batch is checked exactly once,
    every clean batch's rows land in `stored`, every dirty batch's rows
    land in `quarantined`, and `total_in == total_out` always holds so a
    batch can never silently vanish between intake and the store.
    """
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
        raise AssertionError(f"batch routing lost rows: {total_in} in, {total_out} out")

    return {
        "stored": stored,
        "quarantined": quarantined,
        "reports": reports,
        "total_in": total_in,
        "total_out": total_out,
    }
