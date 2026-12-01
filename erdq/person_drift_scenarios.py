"""31 seeded schema-drift scenarios for the four person source feeds
(11 renamed columns, 10 changed types, 10 silent unit swaps), matching the
facility side's 11/10/10 structure exactly, plus clean batches used to
measure false holds. Mirrors erdq/drift_scenarios.py's construction: each
scenario starts from a real batch produced by erdq.person.BUILDERS, then
applies one deliberate corruption.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

import pandas as pd

from erdq.person import AGE_REFERENCE_DATE, PERSON_SOURCE_SYSTEMS, BUILDERS, generate_people

BATCH_SIZE = 400
_PERSON_POOL = 800


def _clean_batch(source_system: str, seed: int) -> pd.DataFrame:
    people = generate_people(_PERSON_POOL, seed=seed)
    rng = random.Random(seed * 31 + 7)
    return BUILDERS[source_system](people, BATCH_SIZE, rng)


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
class PersonDriftScenario:
    name: str
    category: str
    source_system: str
    df: pd.DataFrame


# --- category 1: renamed columns (11 scenarios) ---------------------------
_RENAME_SCENARIOS = [
    ("loyalty", "person_id", "loyalty_id_code"),
    ("loyalty", "reported_age", "age_at_enrollment"),
    ("loyalty", "phone", "contact_phone"),
    ("support", "person_id", "ticket_number"),
    ("support", "name", "customer_name"),
    ("support", "date_of_birth", "dob"),
    ("survey", "person_id", "response_code"),
    ("survey", "name", "partial_name"),
    ("warranty", "person_id", "registration_code"),
    ("warranty", "phone", "customer_phone"),
    ("warranty", "entity_id", "customer_ref"),
]

# --- category 2: changed types (10 scenarios) ------------------------------
_TYPE_SCENARIOS = [
    ("loyalty", "reported_age", "to_string"),
    ("loyalty", "person_id", "to_int"),
    ("loyalty", "name", "to_categorical"),
    ("support", "reported_age", "to_string"),
    ("support", "person_id", "to_categorical"),
    ("support", "name", "to_categorical"),
    ("survey", "reported_age", "to_string"),
    ("survey", "entity_id", "to_categorical"),
    ("warranty", "reported_age", "to_string"),
    ("warranty", "person_id", "to_int"),
]

# --- category 3: silent unit swaps (10 scenarios) --------------------------
_UNIT_SWAP_SCENARIOS = [
    ("loyalty", "reported_age", "age_years_to_birth_year", 501),
    ("loyalty", "reported_age", "age_years_to_birth_year", 502),
    ("loyalty", "reported_age", "age_years_to_birth_year", 503),
    ("support", "reported_age", "age_years_to_birth_year", 504),
    ("support", "reported_age", "age_years_to_birth_year", 505),
    ("support", "reported_age", "age_years_to_birth_year", 506),
    ("survey", "reported_age", "birth_year_to_age_years", 507),
    ("survey", "reported_age", "birth_year_to_age_years", 508),
    ("warranty", "reported_age", "birth_year_to_age_years", 509),
    ("warranty", "reported_age", "birth_year_to_age_years", 510),
]

assert len(_RENAME_SCENARIOS) == 11
assert len(_TYPE_SCENARIOS) == 10
assert len(_UNIT_SWAP_SCENARIOS) == 10
TOTAL_PERSON_DRIFT_SCENARIOS = len(_RENAME_SCENARIOS) + len(_TYPE_SCENARIOS) + len(_UNIT_SWAP_SCENARIOS)
assert TOTAL_PERSON_DRIFT_SCENARIOS == 31


def build_person_drift_scenarios(base_seed: int = 19000) -> list[PersonDriftScenario]:
    scenarios: list[PersonDriftScenario] = []

    for i, (source, old, new) in enumerate(_RENAME_SCENARIOS):
        base = _clean_batch(source, base_seed + i)
        df = _rename(base, old, new)
        scenarios.append(
            PersonDriftScenario(
                name=f"rename_{source}_{old}_to_{new}", category="renamed_column", source_system=source, df=df
            )
        )

    for i, (source, col, op) in enumerate(_TYPE_SCENARIOS):
        base = _clean_batch(source, base_seed + 100 + i)
        df = _retype(base, col, op)
        scenarios.append(
            PersonDriftScenario(
                name=f"retype_{source}_{col}_{op}", category="changed_type", source_system=source, df=df
            )
        )

    for i, (source, col, op, sub_seed) in enumerate(_UNIT_SWAP_SCENARIOS):
        base = _clean_batch(source, base_seed + 200 + sub_seed)
        df = _swap_age_unit(base, col, op)
        scenarios.append(
            PersonDriftScenario(
                name=f"unitswap_{source}_{col}_{op}_{i}", category="unit_swap", source_system=source, df=df
            )
        )

    assert len(scenarios) == 31
    return scenarios


def build_person_clean_scenarios(count_per_source: int = 5, base_seed: int = 15000) -> list[PersonDriftScenario]:
    scenarios = []
    for source_idx, source in enumerate(PERSON_SOURCE_SYSTEMS):
        for i in range(count_per_source):
            df = _clean_batch(source, base_seed + i * 17 + source_idx * 97)
            scenarios.append(PersonDriftScenario(name=f"clean_{source}_{i}", category="clean", source_system=source, df=df))
    return scenarios
