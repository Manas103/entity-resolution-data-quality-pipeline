"""Orchestrates entity + source-record generation into one evaluation set.

"200,000 synthetic records" refers to the total row count across the four
source-system tables combined (70,000 WMS + 60,000 ERP + 40,000 utility +
30,000 insurance), each row a record of one of 50,000 true underlying
facility entities. Records are drawn with replacement from the entity
pool, so a real facility can appear zero, one, or several times within a
system and across systems; that overlap is what the matcher has to
recover, and it is exactly what real multi-source master data looks like
after an acquisition.
"""

from __future__ import annotations

import random

import pandas as pd

from erdq import reference as ref
from erdq.entities import generate_entities
from erdq.sources import BUILDERS


def generate_dataset(seed: int = 20260401) -> tuple[pd.DataFrame, pd.DataFrame]:
    entities = generate_entities(ref.N_ENTITIES, seed=seed)

    frames = []
    for i, source in enumerate(ref.SOURCE_SYSTEMS):
        n = ref.SOURCE_RECORD_COUNTS[source]
        # a distinct, deterministic sub-seed per source so changing one
        # source's record count does not reshuffle another source's draws
        source_rng = random.Random(seed * 1000 + i)
        df = BUILDERS[source](entities, n, source_rng)
        df.insert(0, "source_system", source)
        frames.append(df)

    records = pd.concat(frames, ignore_index=True)
    records.insert(0, "record_id", [f"REC-{i:07d}" for i in range(len(records))])
    return entities, records


def save_dataset(entities: pd.DataFrame, records: pd.DataFrame, out_dir: str) -> None:
    import os

    os.makedirs(out_dir, exist_ok=True)
    entities.to_parquet(os.path.join(out_dir, "entities.parquet"), index=False)
    records.to_parquet(os.path.join(out_dir, "records.parquet"), index=False)
