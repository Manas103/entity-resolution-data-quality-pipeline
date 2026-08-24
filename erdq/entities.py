"""Generates the true, unobserved entity registry.

Nothing downstream of this module (blocking, matching, evaluation) is
allowed to read this table directly except the ground-truth evaluator;
the generator uses it to build source-system records, and the pipeline is
scored against the entity_id column it assigns.
"""

from __future__ import annotations

import random

import pandas as pd

from erdq import reference as ref


def generate_entities(n: int, seed: int) -> pd.DataFrame:
    """Builds n true, distinct facility entities.

    Each entity has a canonical name, address, and two capacity figures
    (storage area, max payload) in their canonical (imperial) units. This
    is the single truth every source system's record is a corrupted view
    of.
    """
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        state = rng.choice(ref.STATES)
        city = rng.choice(ref.CITIES_BY_STATE[state])
        street_num = rng.randint(100, 9899)
        street_name = rng.choice(ref.STREET_NAMES)
        street_type = rng.choice(ref.STREET_TYPES_CANONICAL)
        noun = rng.choice(ref.FACILITY_NOUNS)
        # not every facility carries a legal-entity suffix
        suffix = rng.choice(ref.LEGAL_SUFFIXES) if rng.random() < 0.55 else ""

        base_name = f"{street_name} {noun}"
        canonical_name = f"{base_name} {suffix}".strip()

        zip5 = f"{rng.randint(10000, 99999)}"
        # storage capacity 5,000 to 800,000 sqft, log-ish spread so most
        # facilities are mid-sized with a real tail of large DCs
        storage_capacity_sqft = round(rng.lognormvariate(10.5, 0.7), 1)
        storage_capacity_sqft = max(5_000.0, min(800_000.0, storage_capacity_sqft))
        # payload capacity correlates loosely with floor area
        max_payload_lbs = round(
            storage_capacity_sqft * rng.uniform(8.0, 22.0), 1
        )
        opened_year = rng.randint(1985, 2024)

        rows.append(
            {
                "entity_id": f"ENT-{i:06d}",
                "canonical_name": canonical_name,
                "street_number": street_num,
                "street_name": street_name,
                "street_type": street_type,
                "city": city,
                "state": state,
                "zip5": zip5,
                "storage_capacity_sqft": storage_capacity_sqft,
                "max_payload_lbs": max_payload_lbs,
                "opened_year": opened_year,
            }
        )
    return pd.DataFrame(rows)
