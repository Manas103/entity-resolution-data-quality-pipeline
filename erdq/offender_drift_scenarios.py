"""31 seeded schema-drift scenarios for the four offender platform feeds
(11 renamed columns, 10 changed types, 10 silent unit swaps), matching the
facility side's 11/10/10 structure exactly, plus clean batches used to
measure false holds. Mirrors erdq/drift_scenarios.py's construction: each
scenario starts from a real batch produced by erdq.offender.BUILDERS, then
applies one deliberate corruption.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

import pandas as pd

from erdq.offender import AGE_REFERENCE_DATE, OFFENDER_SOURCE_SYSTEMS, BUILDERS, generate_offenders

BATCH_SIZE = 400
_OFFENDER_POOL = 800


def _clean_batch(source_system: str, seed: int) -> pd.DataFrame:
    offenders = generate_offenders(_OFFENDER_POOL, seed=seed)
    rng = random.Random(seed * 31 + 7)
    return BUILDERS[source_system](offenders, BATCH_SIZE, rng)


def _rename(df: pd.DataFrame, old: str, new: str) -> pd.DataFrame:
    return df.rename(columns={old: new})


def _retype(df: pd.DataFrame, col: str, op: str) -> pd.DataFrame:
    df = df.copy()
    if op == "to_string":
        df[col] = df[col].astype(str)
    elif op == "to_int":
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype("int64")
    elif op == "to_categorical":
        df[col] = df[col].astype("category")
    else:
        raise ValueError(f"unknown retype op {op}")
    return df


def _swap_age_unit(df: pd.DataFrame, col: str, op: str) -> pd.DataFrame:
    """age_years_to_birth_year and birth_year_to_age_years are the same
    linear inverse (ref_year - value) applied to opposite starting
    conventions; kept as two named ops, matching drift_scenarios.py's
    four-named-ops style, for scenario-name clarity."""
    df = df.copy()
    if op not in ("age_years_to_birth_year", "birth_year_to_age_years"):
        raise ValueError(f"unknown age unit-swap op {op}")
    ref_year = AGE_REFERENCE_DATE.year
    df[col] = df[col].apply(lambda v: ref_year - v)
    return df


@dataclass
class OffenderDriftScenario:
    name: str
    category: str
    source_system: str
    df: pd.DataFrame


# --- category 1: renamed columns (11 scenarios) ---------------------------
_RENAME_SCENARIOS = [
    ("pos_loyalty", "person_id", "loyalty_id_code"),
    ("pos_loyalty", "reported_age", "age_at_enrollment"),
    ("pos_loyalty", "phone", "contact_phone"),
    ("case_mgmt", "person_id", "case_number"),
    ("case_mgmt", "name", "subject_name"),
    ("case_mgmt", "date_of_birth", "dob"),
    ("eas_alarm", "person_id", "incident_code"),
    ("eas_alarm", "name", "partial_name"),
    ("return_auth", "person_id", "auth_code"),
    ("return_auth", "phone", "customer_phone"),
    ("return_auth", "offender_id", "subject_ref"),
]

# --- category 2: changed types (10 scenarios) ------------------------------
_TYPE_SCENARIOS = [
    ("pos_loyalty", "reported_age", "to_string"),
    ("pos_loyalty", "person_id", "to_int"),
    ("pos_loyalty", "name", "to_categorical"),
    ("case_mgmt", "reported_age", "to_string"),
    ("case_mgmt", "person_id", "to_categorical"),
    ("case_mgmt", "name", "to_categorical"),
    ("eas_alarm", "reported_age", "to_string"),
    ("eas_alarm", "offender_id", "to_categorical"),
    ("return_auth", "reported_age", "to_string"),
    ("return_auth", "person_id", "to_int"),
]

# --- category 3: silent unit swaps (10 scenarios) --------------------------
_UNIT_SWAP_SCENARIOS = [
    ("pos_loyalty", "reported_age", "age_years_to_birth_year", 501),
    ("pos_loyalty", "reported_age", "age_years_to_birth_year", 502),
    ("pos_loyalty", "reported_age", "age_years_to_birth_year", 503),
    ("case_mgmt", "reported_age", "age_years_to_birth_year", 504),
    ("case_mgmt", "reported_age", "age_years_to_birth_year", 505),
    ("case_mgmt", "reported_age", "age_years_to_birth_year", 506),
    ("eas_alarm", "reported_age", "birth_year_to_age_years", 507),
    ("eas_alarm", "reported_age", "birth_year_to_age_years", 508),
    ("return_auth", "reported_age", "birth_year_to_age_years", 509),
    ("return_auth", "reported_age", "birth_year_to_age_years", 510),
]

assert len(_RENAME_SCENARIOS) == 11
assert len(_TYPE_SCENARIOS) == 10
assert len(_UNIT_SWAP_SCENARIOS) == 10
TOTAL_OFFENDER_DRIFT_SCENARIOS = len(_RENAME_SCENARIOS) + len(_TYPE_SCENARIOS) + len(_UNIT_SWAP_SCENARIOS)
assert TOTAL_OFFENDER_DRIFT_SCENARIOS == 31


def build_offender_drift_scenarios(base_seed: int = 19000) -> list[OffenderDriftScenario]:
    scenarios: list[OffenderDriftScenario] = []

    for i, (source, old, new) in enumerate(_RENAME_SCENARIOS):
        base = _clean_batch(source, base_seed + i)
        df = _rename(base, old, new)
        scenarios.append(
            OffenderDriftScenario(
                name=f"rename_{source}_{old}_to_{new}", category="renamed_column", source_system=source, df=df
            )
        )

    for i, (source, col, op) in enumerate(_TYPE_SCENARIOS):
        base = _clean_batch(source, base_seed + 100 + i)
        df = _retype(base, col, op)
        scenarios.append(
            OffenderDriftScenario(
                name=f"retype_{source}_{col}_{op}", category="changed_type", source_system=source, df=df
            )
        )

    for i, (source, col, op, sub_seed) in enumerate(_UNIT_SWAP_SCENARIOS):
        base = _clean_batch(source, base_seed + 200 + sub_seed)
        df = _swap_age_unit(base, col, op)
        scenarios.append(
            OffenderDriftScenario(
                name=f"unitswap_{source}_{col}_{op}_{i}", category="unit_swap", source_system=source, df=df
            )
        )

    assert len(scenarios) == 31
    return scenarios


def build_offender_clean_scenarios(count_per_source: int = 5, base_seed: int = 15000) -> list[OffenderDriftScenario]:
    scenarios = []
    for source_idx, source in enumerate(OFFENDER_SOURCE_SYSTEMS):
        for i in range(count_per_source):
            df = _clean_batch(source, base_seed + i * 17 + source_idx * 97)
            scenarios.append(OffenderDriftScenario(name=f"clean_{source}_{i}", category="clean", source_system=source, df=df))
    return scenarios
