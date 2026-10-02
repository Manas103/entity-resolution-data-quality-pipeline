"""Generates the true, unobserved spare-parts material master and the three
disagreeing source feeds this extension resolves it across.

Parallel in spirit to entities.py + sources.py (facility side) and
offender.py (Asset Protection Extension), but for a SAP-PM-shaped spare
parts master: a material master, an equipment registry (standing in for
SAP-PM's functional-location/equipment hierarchy), and a bill-of-materials
link between the two. "SAP-PM-shaped" means the data model only (material
master, equipment BOM, storage-location semantics); nothing here talks to
a real SAP instance, and no real plant data appears anywhere in this
repository.

Three source systems, each a corrupted, partial view of the same 15,000
true materials:

  storeroom_counts  a physical-inventory bin-card system. Two generations
                    of part-number convention coexist here on purpose (a
                    pre-upgrade legacy convention that drops the revision
                    code, and a post-upgrade convention that matches the
                    canonical form), because that is what a storeroom
                    actually looks like a year into an ERP migration:
                    some bin cards get relabeled, most do not.
  purchase_orders   three years of PO line history from the vendor side,
                    one flat, separator-free part-number convention (the
                    vendor's own catalog export format), with occasional
                    OCR noise and fat-finger transposition typos.
  equipment_bom     equipment bill-of-materials extracts, the only source
                    that carries a parent_equipment_id; a reversed,
                    slash-separated catalog convention typical of an
                    engineering drawing system.

Four manufacturer part-number conventions in total (canonical,
storeroom-legacy, vendor-flat, and equipment-bom/catalog), counted across
the three sources exactly as the README's Honest framing section states.

All 15,000 materials, the 2,000-unit equipment registry, and all 60,000
source rows are fabricated by this module's RNG; no real material master,
vendor, or plant record appears anywhere in this repository.
"""

from __future__ import annotations

import random

import pandas as pd

from erdq.sources import _ocr_typo, _transpose_typo

MANUFACTURERS = ["SEW", "SKF", "ABB", "SQD", "PHX", "FES", "DAN", "PAR"]

PART_NOUNS = [
    "Bearing, Ball", "Bearing, Roller", "Seal, Oil", "Seal, Shaft",
    "Contactor, 3-Pole", "Relay, Control", "Sensor, Proximity",
    "Valve, Solenoid", "Belt, V-Type", "Coupling, Flexible",
    "Filter, Hydraulic", "Gasket, Flange", "Sprocket, Roller Chain",
    "Fuse, Cartridge", "Switch, Limit", "Connector, Terminal Block",
    "Cable, Control", "Motor, AC Induction", "Drive, VFD",
    "Gearbox, Helical",
]
SPEC_SUFFIXES = ["", "-2RS", "VDC", "VAC", "MM", "A", "HP", "-FLG"]

# full word -> the abbreviation a storeroom bin card or a vendor PO line
# renders it as; used to corrupt descriptions on generation and to expand
# them back during normalization (spareparts_normalize.expand_abbreviations)
ABBREVIATIONS = {
    "Bearing": "BRG", "Contactor": "CONT", "Connector": "CONN",
    "Sensor": "SNSR", "Valve": "VLV", "Coupling": "CPLG",
    "Filter": "FLTR", "Gasket": "GSKT", "Sprocket": "SPKT",
    "Switch": "SW", "Cable": "CBL", "Motor": "MTR", "Gearbox": "GRBX",
    "Relay": "RLY", "Seal": "SL", "Fuse": "FUS", "Belt": "BLT",
    "Drive": "DRV",
}

SOURCE_SYSTEMS = ["storeroom_counts", "purchase_orders", "equipment_bom"]

# fixed so the total is exactly 60,000, the figure the README claims
SOURCE_RECORD_COUNTS = {
    "storeroom_counts": 25_000,
    "purchase_orders": 25_000,
    "equipment_bom": 10_000,
}
assert sum(SOURCE_RECORD_COUNTS.values()) == 60_000

N_MATERIALS = 15_000
N_EQUIPMENT = 2_000
EQUIPMENT_DECOMMISSION_RATE = 0.15

# material indices 0..199: exactly one parent equipment, forced
# decommissioned (the 200 seeded true-obsolete materials the README
# claims). Indices 200..499: exactly one parent equipment, forced active
# (the 300-strong negative control: structurally identical to the seeded
# obsolete group, single parent, but must NOT be flagged obsolete).
# Indices 500..3499: 2-4 parent equipment units, at least one forced
# active so the true-obsolete count never drifts above 200 by chance.
# Indices 3500..14999: no parent equipment at all (generic, multi-asset
# stock, never obsolete-eligible).
N_OBSOLETE_SEED = 200
N_OBSOLETE_NEGATIVE_CONTROL = 300
N_MULTI_PARENT = 3_000
OBSOLETE_SEED_START = 0
NEGATIVE_CONTROL_START = N_OBSOLETE_SEED
MULTI_PARENT_START = N_OBSOLETE_SEED + N_OBSOLETE_NEGATIVE_CONTROL
NO_PARENT_START = MULTI_PARENT_START + N_MULTI_PARENT

# material indices reserved for the 300 seeded hard-duplicate pairs (see
# generate_spareparts_dataset): placed inside the multi-parent band so
# reserving them does not touch the obsolescence ground truth above.
N_HARD_DUPLICATE_SEED = 300
HARD_DUPLICATE_SEED_START = MULTI_PARENT_START
HARD_DUPLICATE_SEED_INDICES = list(
    range(HARD_DUPLICATE_SEED_START, HARD_DUPLICATE_SEED_START + N_HARD_DUPLICATE_SEED)
)
OBSOLESCENCE_SEED_INDICES = list(range(0, NEGATIVE_CONTROL_START + N_OBSOLETE_NEGATIVE_CONTROL))


def generate_equipment_registry(n: int, seed: int, decommission_rate: float = EQUIPMENT_DECOMMISSION_RATE) -> pd.DataFrame:
    rng = random.Random(seed)
    rows = [
        {"equipment_id": f"EQUIP-{i:05d}", "decommissioned": rng.random() < decommission_rate}
        for i in range(n)
    ]
    return pd.DataFrame(rows)


def _canonical_pn(mfr: str, digits: int, rev: str) -> str:
    return f"{mfr}-{digits:05d}-{rev}"


def generate_materials(n: int, equipment: pd.DataFrame, seed: int) -> pd.DataFrame:
    """Builds n true, distinct spare-parts materials and assigns each a
    parent-equipment linkage band per the module docstring's layout. This
    is the single truth every source record is a corrupted, partial view
    of, the same role entities.py/offender.py play on the facility and
    offender sides.
    """
    rng = random.Random(seed)
    decommissioned_ids = equipment.loc[equipment.decommissioned, "equipment_id"].tolist()
    active_ids = equipment.loc[~equipment.decommissioned, "equipment_id"].tolist()
    all_ids = equipment["equipment_id"].tolist()

    rows = []
    for i in range(n):
        mfr = rng.choice(MANUFACTURERS)
        digits = rng.randint(100, 99999)
        rev = f"{rng.choice('ABCD')}{rng.randint(1, 9)}"
        noun = rng.choice(PART_NOUNS)
        spec = f"{rng.randint(10, 9999)}{rng.choice(SPEC_SUFFIXES)}"
        description = f"{noun}, {spec}"
        uom = rng.choices(["EA", "BX", "CS"], weights=[0.7, 0.2, 0.1])[0]
        pack_size = {"EA": 1, "BX": 10, "CS": 50}[uom]
        unit_price = round(rng.uniform(2.5, 1800.0), 2)

        if i < NEGATIVE_CONTROL_START:
            parents = [rng.choice(decommissioned_ids)]
            obsolete_true = True
        elif i < MULTI_PARENT_START:
            parents = [rng.choice(active_ids)]
            obsolete_true = False
        elif i < NO_PARENT_START:
            k = rng.randint(2, 4)
            parents = rng.choices(all_ids, k=k)
            if all(equipment.set_index("equipment_id").loc[p, "decommissioned"] for p in parents):
                parents[0] = rng.choice(active_ids)
            obsolete_true = False
        else:
            parents = []
            obsolete_true = False

        rows.append(
            {
                "material_id": f"MAT-{i:06d}",
                "manufacturer": mfr,
                "part_digits": digits,
                "part_revision": rev,
                "mfr_part_number_canonical": _canonical_pn(mfr, digits, rev),
                "description": description,
                "uom": uom,
                "pack_size": pack_size,
                "unit_price": unit_price,
                "parent_equipment_ids": parents,
                "obsolete_true": obsolete_true,
            }
        )
    materials = pd.DataFrame(rows)
    assert int(materials["obsolete_true"].sum()) == N_OBSOLETE_SEED
    return materials


def _storeroom_description(desc: str, rng: random.Random, forced: bool) -> str:
    text = desc
    if forced or rng.random() < 0.5:
        for full, abbr in ABBREVIATIONS.items():
            text = text.replace(full, abbr)
    text = text.upper()
    if forced or rng.random() < 0.3:
        text = text[:18]
    return text


def _po_description(desc: str, rng: random.Random, forced: bool) -> str:
    text = desc
    if forced or rng.random() < 0.35:
        for full, abbr in ABBREVIATIONS.items():
            text = text.replace(full, abbr)
    if forced or rng.random() < 0.08:
        text = _ocr_typo(text, rng, rate=0.2 if forced else 0.1)
    return text


def _bom_description(desc: str, rng: random.Random) -> str:
    if rng.random() < 0.4:
        return f"{desc} (ASSY REF)"
    return desc


def build_storeroom_records(materials: pd.DataFrame, n: int, rng: random.Random, forced_first: list[int] | None = None) -> pd.DataFrame:
    forced_first = forced_first or []
    ids = list(range(len(materials)))
    picks = list(forced_first) + rng.choices(ids, k=n - len(forced_first))
    rows = []
    for seq, idx in enumerate(picks):
        m = materials.iloc[idx]
        forced = seq < len(forced_first)
        use_legacy = forced or rng.random() < 0.6
        digits_str = f"{m.part_digits:05d}"
        if use_legacy and (forced or rng.random() < 0.03):
            digits_str = _transpose_typo(digits_str, rng)
        pn = f"{m.manufacturer} {digits_str}" if use_legacy else _canonical_pn(m.manufacturer, m.part_digits, m.part_revision)
        rows.append(
            {
                "source_record_id": f"STRM-{seq:07d}",
                "description": _storeroom_description(m.description, rng, forced),
                "mfr_part_number": pn,
                "manufacturer": m.manufacturer if rng.random() < 0.4 else "",
                "uom": m.uom,
                "quantity": float(rng.randint(0, 250)),
                "unit_price": None,
                "storage_location": f"WH{rng.randint(1,3)}-{rng.choice('ABCD')}-{rng.randint(1,40):02d}-{rng.randint(1,6):02d}",
                "parent_equipment_id": "",
                "record_date": "",
                "material_id": m.material_id,
            }
        )
    return pd.DataFrame(rows)


def build_po_records(materials: pd.DataFrame, n: int, rng: random.Random, forced_first: list[int] | None = None) -> pd.DataFrame:
    forced_first = forced_first or []
    ids = list(range(len(materials)))
    picks = list(forced_first) + rng.choices(ids, k=n - len(forced_first))
    rows = []
    for seq, idx in enumerate(picks):
        m = materials.iloc[idx]
        forced = seq < len(forced_first)
        pn = f"{m.manufacturer}{m.part_digits:05d}{m.part_revision}".lower()
        if forced or rng.random() < 0.05:
            pn = _transpose_typo(pn, rng)
        order_uom = m.uom
        order_qty = float(rng.randint(1, 20))
        year = 2023 + (seq % 3)
        month = rng.randint(1, 12)
        day = rng.randint(1, 28)
        rows.append(
            {
                "source_record_id": f"PO-{seq:07d}",
                "description": _po_description(m.description, rng, forced),
                "mfr_part_number": pn,
                "manufacturer": m.manufacturer if rng.random() < 0.3 else "",
                "uom": order_uom,
                "quantity": order_qty,
                "unit_price": round(m.unit_price * rng.uniform(0.9, 1.15), 2),
                "storage_location": "",
                "parent_equipment_id": "",
                "record_date": f"{year:04d}-{month:02d}-{day:02d}",
                "material_id": m.material_id,
            }
        )
    return pd.DataFrame(rows)


def build_bom_records(materials: pd.DataFrame, n: int, rng: random.Random, forced_first: list[int] | None = None) -> pd.DataFrame:
    """forced_first materials are guaranteed at least one BOM appearance so
    the obsolescence benchmark measures matching-and-detection quality, not
    whether a seeded material happened to be drawn into the BOM feed at
    all; see the README's Honest framing for why this is seeded rather than
    left to chance.
    """
    forced_first = forced_first or []
    eligible = materials.index[materials["parent_equipment_ids"].map(len) > 0].tolist()
    picks = list(forced_first) + rng.choices(eligible, k=n - len(forced_first))
    rows = []
    for seq, idx in enumerate(picks):
        m = materials.iloc[idx]
        parent = rng.choice(m.parent_equipment_ids)
        pn = f"{m.part_digits:05d}-{m.part_revision}/{m.manufacturer}"
        if rng.random() < 0.02:
            pn = _transpose_typo(pn, rng)
        rows.append(
            {
                "source_record_id": f"BOM-{seq:07d}",
                "description": _bom_description(m.description, rng),
                "mfr_part_number": pn,
                "manufacturer": m.manufacturer,
                "uom": "EA",
                "quantity": float(rng.randint(1, 4)),
                "unit_price": None,
                "storage_location": "",
                "parent_equipment_id": parent,
                "record_date": "",
                "material_id": m.material_id,
            }
        )
    return pd.DataFrame(rows)


BUILDERS = {
    "storeroom_counts": build_storeroom_records,
    "purchase_orders": build_po_records,
    "equipment_bom": build_bom_records,
}


def generate_spareparts_dataset(seed: int = 20260815) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[tuple[str, str]]]:
    """Orchestrates equipment + material generation and the three source
    builders into one 60,000-row evaluation set, the spareparts analog of
    erdq.generator.generate_dataset / erdq.offender.generate_offender_dataset.

    Returns (equipment, materials, records, seeded_duplicate_pairs).
    seeded_duplicate_pairs is exactly 300 (record_id_a, record_id_b) pairs,
    one storeroom record and one purchase-order record for the same true
    material, each forced through that source's hardest corruption branch
    (see build_storeroom_records / build_po_records), deterministic given
    seed.
    """
    equipment = generate_equipment_registry(N_EQUIPMENT, seed=seed)
    materials = generate_materials(N_MATERIALS, equipment, seed=seed + 1)

    storeroom_rng = random.Random(seed * 1000 + 0)
    po_rng = random.Random(seed * 1000 + 1)
    bom_rng = random.Random(seed * 1000 + 2)

    storeroom_df = build_storeroom_records(
        materials, SOURCE_RECORD_COUNTS["storeroom_counts"], storeroom_rng, forced_first=HARD_DUPLICATE_SEED_INDICES
    )
    po_df = build_po_records(
        materials, SOURCE_RECORD_COUNTS["purchase_orders"], po_rng, forced_first=HARD_DUPLICATE_SEED_INDICES
    )
    bom_df = build_bom_records(
        materials, SOURCE_RECORD_COUNTS["equipment_bom"], bom_rng, forced_first=OBSOLESCENCE_SEED_INDICES
    )

    frames = [storeroom_df, po_df, bom_df]
    for df, source in zip(frames, SOURCE_SYSTEMS):
        df.insert(0, "source_system", source)
    records = pd.concat(frames, ignore_index=True)
    records.insert(0, "record_id", [f"SPREC-{i:07d}" for i in range(len(records))])

    storeroom_offset = 0
    po_offset = len(storeroom_df)
    seeded_duplicate_pairs = [
        (f"SPREC-{storeroom_offset + i:07d}", f"SPREC-{po_offset + i:07d}")
        for i in range(N_HARD_DUPLICATE_SEED)
    ]
    assert len(seeded_duplicate_pairs) == 300
    for a, b in seeded_duplicate_pairs[:3]:
        assert records.loc[records.record_id == a, "material_id"].iloc[0] == records.loc[records.record_id == b, "material_id"].iloc[0]

    return equipment, materials, records, seeded_duplicate_pairs
