"""31 seeded schema-drift scenarios, across the three categories drift.py
detects, plus a set of clean batches used to measure false holds.

Each scenario starts from a real batch produced by the same source-system
builders in sources.py (so the "clean" starting point is exactly what the
entity-resolution side of this project also matches on), then applies one
deliberate corruption. The corruption functions reuse the same conversion
factors sources.py and normalize.py already share (erdq.reference), which
is what makes a "silent unit swap" scenario here indistinguishable, at the
row level, from a real upstream mistake.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

import pandas as pd

from erdq import reference as ref
from erdq.entities import generate_entities
from erdq.sources import BUILDERS

BATCH_SIZE = 400
_ENTITY_POOL = 800


def _clean_batch(source_system: str, seed: int) -> pd.DataFrame:
    entities = generate_entities(_ENTITY_POOL, seed=seed)
    rng = random.Random(seed * 31 + 7)
    return BUILDERS[source_system](entities, BATCH_SIZE, rng)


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


def _swap_unit(df: pd.DataFrame, col: str, op: str) -> pd.DataFrame:
    df = df.copy()
    factor = {
        "sqft_to_sqm": ref.SQM_PER_SQFT,
        "sqm_to_sqft": ref.SQFT_PER_SQM,
        "lbs_to_kg": ref.KG_PER_LBS,
        "kg_to_lbs": ref.LBS_PER_KG,
    }[op]
    df[col] = df[col] * factor
    return df


@dataclass
class DriftScenario:
    name: str
    category: str
    source_system: str
    df: pd.DataFrame


# --- category 1: renamed columns (11 scenarios) ---------------------------
_RENAME_SCENARIOS = [
    ("wms", "facility_id", "facility_code"),
    ("wms", "storage_capacity", "storage_sqft"),
    ("wms", "city", "facility_city"),
    ("erp", "facility_name", "plant_name"),
    ("erp", "zip5", "postal_code"),
    ("erp", "state", "state_code"),
    ("utility", "street_address", "address_line1"),
    ("utility", "max_payload", "payload_capacity"),
    ("insurance", "city", "city_name"),
    ("insurance", "entity_id", "entity_ref"),
    ("insurance", "facility_id", "policy_facility_id"),
]

# --- category 2: changed types (10 scenarios) ------------------------------
_TYPE_SCENARIOS = [
    ("wms", "storage_capacity", "to_string"),
    ("wms", "zip5", "to_int"),
    ("wms", "max_payload", "to_string"),
    ("erp", "max_payload", "to_string"),
    ("erp", "entity_id", "to_categorical"),
    ("erp", "storage_capacity", "to_string"),
    ("utility", "storage_capacity", "to_string"),
    ("utility", "zip5", "to_int"),
    ("insurance", "storage_capacity", "to_string"),
    ("insurance", "facility_id", "to_categorical"),
]

# --- category 3: silent unit swaps (10 scenarios) --------------------------
_UNIT_SWAP_SCENARIOS = [
    ("wms", "storage_capacity", "sqft_to_sqm", 101),
    ("wms", "max_payload", "lbs_to_kg", 102),
    ("erp", "storage_capacity", "sqm_to_sqft", 103),
    ("erp", "max_payload", "kg_to_lbs", 104),
    ("utility", "storage_capacity", "sqft_to_sqm", 105),
    ("utility", "max_payload", "lbs_to_kg", 106),
    ("insurance", "storage_capacity", "sqft_to_sqm", 107),
    ("insurance", "max_payload", "lbs_to_kg", 108),
    ("wms", "storage_capacity", "sqft_to_sqm", 109),
    ("erp", "storage_capacity", "sqm_to_sqft", 110),
]

assert len(_RENAME_SCENARIOS) == 11
assert len(_TYPE_SCENARIOS) == 10
assert len(_UNIT_SWAP_SCENARIOS) == 10
TOTAL_DRIFT_SCENARIOS = len(_RENAME_SCENARIOS) + len(_TYPE_SCENARIOS) + len(_UNIT_SWAP_SCENARIOS)
assert TOTAL_DRIFT_SCENARIOS == 31


def build_drift_scenarios(base_seed: int = 9000) -> list[DriftScenario]:
    scenarios: list[DriftScenario] = []

    for i, (source, old, new) in enumerate(_RENAME_SCENARIOS):
        base = _clean_batch(source, base_seed + i)
        df = _rename(base, old, new)
        scenarios.append(
            DriftScenario(
                name=f"rename_{source}_{old}_to_{new}",
                category="renamed_column",
                source_system=source,
                df=df,
            )
        )

    for i, (source, col, op) in enumerate(_TYPE_SCENARIOS):
        base = _clean_batch(source, base_seed + 100 + i)
        df = _retype(base, col, op)
        scenarios.append(
            DriftScenario(
                name=f"retype_{source}_{col}_{op}",
                category="changed_type",
                source_system=source,
                df=df,
            )
        )

    for i, (source, col, op, sub_seed) in enumerate(_UNIT_SWAP_SCENARIOS):
        base = _clean_batch(source, base_seed + 200 + sub_seed)
        df = _swap_unit(base, col, op)
        scenarios.append(
            DriftScenario(
                name=f"unitswap_{source}_{col}_{op}_{i}",
                category="unit_swap",
                source_system=source,
                df=df,
            )
        )

    assert len(scenarios) == 31
    return scenarios


def build_clean_scenarios(count_per_source: int = 5, base_seed: int = 5000) -> list[DriftScenario]:
    """Untouched batches, one per (source, draw), used to measure false holds."""
    scenarios = []
    for source_idx, source in enumerate(ref.SOURCE_SYSTEMS):
        for i in range(count_per_source):
            df = _clean_batch(source, base_seed + i * 17 + source_idx * 97)
            scenarios.append(
                DriftScenario(
                    name=f"clean_{source}_{i}",
                    category="clean",
                    source_system=source,
                    df=df,
                )
            )
    return scenarios
