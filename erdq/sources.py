"""Per-source-system record generation.

Each of the four source systems below is a corrupted *view* of the same
underlying entity: a different identifier scheme, different spelling and
abbreviation conventions, different units, and different missing-data and
truncation behavior. The corruption functions here are also reused,
unmodified, by drift_scenarios.py so a "silent unit swap" test batch is
built with the exact same conversion factors the matcher has to undo.
"""

from __future__ import annotations

import random

import pandas as pd

from erdq import reference as ref


def _apply_street_type(street_type: str, variants: dict[str, list[str]], rng: random.Random) -> str:
    return rng.choice(variants[street_type])


def _legal_suffix_variant(name: str, rng: random.Random) -> str:
    """Swaps a canonical legal suffix (if present) for one of its variant spellings."""
    for suffix, variants in ref.LEGAL_SUFFIX_VARIANTS.items():
        if name.endswith(suffix):
            base = name[: -len(suffix)].rstrip()
            return f"{base} {rng.choice(variants)}"
    return name


def _ocr_typo(text: str, rng: random.Random, rate: float = 0.15) -> str:
    """Applies OCR-style character confusions to a minority of eligible characters.

    Mirrors what a scanned-paper-to-database migration actually does: a few
    characters get misread, not the whole string.
    """
    out = []
    i = 0
    while i < len(text):
        # try two-character confusions first (rn -> m, cl -> d, vv -> w)
        two = text[i : i + 2]
        if two in ref.OCR_CONFUSIONS and rng.random() < rate:
            out.append(ref.OCR_CONFUSIONS[two])
            i += 2
            continue
        ch = text[i]
        if ch in ref.OCR_CONFUSIONS and rng.random() < rate:
            out.append(ref.OCR_CONFUSIONS[ch])
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _transpose_typo(text: str, rng: random.Random) -> str:
    """Swaps two adjacent characters once, a common manual-entry typo."""
    if len(text) < 4:
        return text
    pos = rng.randint(0, len(text) - 2)
    chars = list(text)
    chars[pos], chars[pos + 1] = chars[pos + 1], chars[pos]
    return "".join(chars)


def _abbreviate_noun(name: str) -> str:
    return (
        name.replace("Distribution Center", "DC")
        .replace("Fulfillment Center", "FC")
        .replace("Logistics Hub", "Hub")
        .replace("Storage Facility", "Storage")
        .replace("Cross-Dock Terminal", "XDock")
        .replace("Regional DC", "RDC")
        .replace("Supply Depot", "Depot")
    )


def build_wms_records(entities: pd.DataFrame, n: int, rng: random.Random) -> pd.DataFrame:
    ids = list(range(len(entities)))
    picks = rng.choices(ids, k=n)
    rows = []
    for seq, idx in enumerate(picks):
        e = entities.iloc[idx]
        street_type = _apply_street_type(e.street_type, ref.STREET_TYPE_VARIANTS, rng)
        rows.append(
            {
                "facility_id": f"WMS-{seq:06d}",
                "facility_name": e.canonical_name,
                "street_address": f"{e.street_number} {e.street_name} {street_type}",
                "city": e.city,
                "state": e.state,
                "zip5": e.zip5,
                "storage_capacity": round(e.storage_capacity_sqft * rng.uniform(0.99, 1.01), 1),
                "max_payload": round(e.max_payload_lbs * rng.uniform(0.99, 1.01), 1),
                "entity_id": e.entity_id,
            }
        )
    return pd.DataFrame(rows)


def build_erp_records(entities: pd.DataFrame, n: int, rng: random.Random) -> pd.DataFrame:
    ids = list(range(len(entities)))
    picks = rng.choices(ids, k=n)
    rows = []
    for seq, idx in enumerate(picks):
        e = entities.iloc[idx]
        state_idx = ref.STATES.index(e.state)
        plant_code = f"P-{e.state}-{(seq * 7 + state_idx) % 99999:05d}"
        name = _legal_suffix_variant(e.canonical_name, rng)
        street_type = rng.choice(ref.STREET_TYPES_CANONICAL)  # ERP stores full type words
        raw_address = f"{e.street_number} {e.street_name} {street_type}"
        # OCR-typo corruption models the scanned-paper migration this
        # source went through; applied to the street portion only
        address = _ocr_typo(raw_address, rng)
        sqm = round(e.storage_capacity_sqft * ref.SQM_PER_SQFT * rng.uniform(0.98, 1.02), 2)
        kg = round(e.max_payload_lbs * ref.KG_PER_LBS * rng.uniform(0.98, 1.02), 2)
        rows.append(
            {
                "facility_id": plant_code,
                "facility_name": name,
                "street_address": address,
                "city": e.city,
                "state": e.state,
                "zip5": e.zip5,
                "storage_capacity": sqm,
                "max_payload": kg,
                "entity_id": e.entity_id,
            }
        )
    return pd.DataFrame(rows)


def build_utility_records(entities: pd.DataFrame, n: int, rng: random.Random) -> pd.DataFrame:
    ids = list(range(len(entities)))
    picks = rng.choices(ids, k=n)
    rows = []
    for seq, idx in enumerate(picks):
        e = entities.iloc[idx]
        if rng.random() < 0.6:
            name = _abbreviate_noun(e.canonical_name)
            # legal suffix is administrative noise a utility billing
            # system generally does not carry
            for suf in ref.LEGAL_SUFFIXES:
                name = name.replace(f" {suf}", "")
        else:
            unit_no = (seq % 9) + 1
            name = f"{e.city} DC #{unit_no}"
        street_type = _apply_street_type(e.street_type, ref.STREET_TYPE_VARIANTS, rng)
        address = f"{e.street_number} {e.street_name} {street_type}"
        zip5 = "" if rng.random() < 0.05 else e.zip5
        capacity = round(round(e.storage_capacity_sqft / 1000.0) * 1000.0, 1)
        payload = round(round(e.max_payload_lbs / 500.0) * 500.0, 1)
        rows.append(
            {
                "facility_id": f"UTIL-ACCT-{seq:08d}",
                "facility_name": name,
                "street_address": address,
                "city": e.city,
                "state": e.state,
                "zip5": zip5,
                "storage_capacity": capacity,
                "max_payload": payload,
                "entity_id": e.entity_id,
            }
        )
    return pd.DataFrame(rows)


def build_insurance_records(entities: pd.DataFrame, n: int, rng: random.Random) -> pd.DataFrame:
    ids = list(range(len(entities)))
    picks = rng.choices(ids, k=n)
    rows = []
    for seq, idx in enumerate(picks):
        e = entities.iloc[idx]
        name = _legal_suffix_variant(e.canonical_name, rng)
        if len(name) > 30:
            name = name[:30].rstrip()
        street_type = _apply_street_type(e.street_type, ref.STREET_TYPE_VARIANTS, rng)
        address = f"{e.street_number} {e.street_name} {street_type}"
        if rng.random() < 0.08:
            address = _transpose_typo(address, rng)
        capacity = round(round(e.storage_capacity_sqft / 100.0) * 100.0, 1)
        payload = round(e.max_payload_lbs * rng.uniform(0.97, 1.03), 1)
        rows.append(
            {
                "facility_id": f"POL-{e.state}-{seq % 99999:05d}",
                "facility_name": name,
                "street_address": address,
                "city": e.city,
                "state": e.state,
                "zip5": e.zip5,
                "storage_capacity": capacity,
                "max_payload": payload,
                "entity_id": e.entity_id,
            }
        )
    return pd.DataFrame(rows)


BUILDERS = {
    "wms": build_wms_records,
    "erp": build_erp_records,
    "utility": build_utility_records,
    "insurance": build_insurance_records,
}
