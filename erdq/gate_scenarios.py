"""30 seeded publish-gate violation scenarios, across the three gates in
gates.py, plus a set of clean batches used to measure false holds.

Mirrors the structure of drift_scenarios.py deliberately: each scenario
starts from a real batch produced by the same source-system builders in
sources.py, then applies one deliberate corruption targeting exactly one
gate, so a false hold or a missed catch can be traced to a single cause.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import timedelta

import pandas as pd

from erdq import reference as ref
from erdq.contacts import AS_OF, attach_freshness
from erdq.entities import generate_entities
from erdq.sources import BUILDERS

BATCH_SIZE = 400
_ENTITY_POOL = 800


def _clean_batch(source_system: str, seed: int) -> pd.DataFrame:
    entities = generate_entities(_ENTITY_POOL, seed=seed)
    rng = random.Random(seed * 31 + 7)
    return BUILDERS[source_system](entities, BATCH_SIZE, rng)


@dataclass
class GateScenario:
    name: str
    category: str
    source_system: str
    df: pd.DataFrame


# --- category 1: freshness (10 scenarios) ----------------------------------
# every row in the batch is aged well past FRESHNESS_SLA_DAYS
_FRESHNESS_SCENARIOS = [
    ("wms", 201), ("wms", 202), ("erp", 203), ("erp", 204),
    ("utility", 205), ("utility", 206), ("insurance", 207),
    ("insurance", 208), ("wms", 209), ("erp", 210),
]

# --- category 2: completeness (10 scenarios) --------------------------------
# a required column is blanked out on most of the batch
_COMPLETENESS_SCENARIOS = [
    ("wms", "facility_name", 301), ("wms", "street_address", 302),
    ("erp", "city", 303), ("erp", "storage_capacity", 304),
    ("utility", "state", 305), ("utility", "max_payload", 306),
    ("insurance", "facility_id", 307), ("insurance", "street_address", 308),
    ("wms", "storage_capacity", 309), ("erp", "facility_name", 310),
]

# --- category 3: referential integrity (10 scenarios) -----------------------
# a fraction of rows get a city that belongs to a different state than the
# one still declared on the row
_REF_INTEGRITY_SCENARIOS = [
    ("wms", 401), ("wms", 402), ("erp", 403), ("erp", 404),
    ("utility", 405), ("utility", 406), ("insurance", 407),
    ("insurance", 408), ("wms", 409), ("erp", 410),
]

assert len(_FRESHNESS_SCENARIOS) == 10
assert len(_COMPLETENESS_SCENARIOS) == 10
assert len(_REF_INTEGRITY_SCENARIOS) == 10
TOTAL_GATE_SCENARIOS = (
    len(_FRESHNESS_SCENARIOS) + len(_COMPLETENESS_SCENARIOS) + len(_REF_INTEGRITY_SCENARIOS)
)
assert TOTAL_GATE_SCENARIOS == 30


def _make_stale(df: pd.DataFrame, source_system: str, seed: int) -> pd.DataFrame:
    # every row aged 30-90 days, far past the 14-day SLA
    return attach_freshness(df, source_system, seed, as_of=AS_OF, age_days_override=(30, 90))


def _make_incomplete(df: pd.DataFrame, column: str, rng: random.Random, blank_fraction: float = 0.5) -> pd.DataFrame:
    out = df.copy()
    n_blank = int(len(out) * blank_fraction)
    idx = rng.sample(range(len(out)), n_blank)
    blank_value = "" if out[column].dtype == object else float("nan")
    out.loc[out.index[idx], column] = blank_value
    return out


def _make_ref_violation(df: pd.DataFrame, rng: random.Random, violate_fraction: float = 0.3) -> pd.DataFrame:
    out = df.copy()
    n_bad = max(1, int(len(out) * violate_fraction))
    idx = rng.sample(range(len(out)), n_bad)
    for i in idx:
        state = out.at[out.index[i], "state"]
        other_states = [s for s in ref.STATES if s != state]
        wrong_state = rng.choice(other_states)
        wrong_city = rng.choice(ref.CITIES_BY_STATE[wrong_state])
        out.at[out.index[i], "city"] = wrong_city
        # state column is left as-is: the row now claims a city that does
        # not belong to the state it still declares
    return out


def build_gate_scenarios(base_seed: int = 7000) -> list:
    scenarios: list = []

    for i, (source, sub_seed) in enumerate(_FRESHNESS_SCENARIOS):
        base = _clean_batch(source, base_seed + sub_seed)
        df = _make_stale(base, source, base_seed + sub_seed)
        scenarios.append(GateScenario(f"stale_{source}_{i}", "freshness", source, df))

    for i, (source, column, sub_seed) in enumerate(_COMPLETENESS_SCENARIOS):
        base = _clean_batch(source, base_seed + sub_seed)
        base = attach_freshness(base, source, base_seed + sub_seed)  # fresh, isolates the completeness signal
        rng = random.Random(base_seed + sub_seed + 1)
        df = _make_incomplete(base, column, rng)
        scenarios.append(GateScenario(f"incomplete_{source}_{column}_{i}", "completeness", source, df))

    for i, (source, sub_seed) in enumerate(_REF_INTEGRITY_SCENARIOS):
        base = _clean_batch(source, base_seed + sub_seed)
        base = attach_freshness(base, source, base_seed + sub_seed)
        rng = random.Random(base_seed + sub_seed + 2)
        df = _make_ref_violation(base, rng)
        scenarios.append(GateScenario(f"refintegrity_{source}_{i}", "referential_integrity", source, df))

    assert len(scenarios) == 30
    return scenarios


def build_clean_gate_scenarios(count_per_source: int = 5, base_seed: int = 6000) -> list:
    """Untouched, fresh, complete, referentially-consistent batches, used
    to measure the gates' false-hold rate."""
    scenarios = []
    for source_idx, source in enumerate(ref.SOURCE_SYSTEMS):
        for i in range(count_per_source):
            seed = base_seed + i * 17 + source_idx * 97
            df = _clean_batch(source, seed)
            df = attach_freshness(df, source, seed)
            scenarios.append(GateScenario(f"clean_{source}_{i}", "clean", source, df))
    return scenarios
