"""Held-field resolution and publish logic for resolved spare-parts
material clusters.

erdq/spareparts_matching.py tells you which storeroom, purchase-order, and
equipment-BOM rows describe the same material. Facility publish
(erdq/publish.py) picks a winning value per column by majority vote or
fixed source priority, a defensible business decision for an address or a
contact. Picking a winning description, part-number rendering, or unit of
measure for a spare part would mean a planner or buyer never learns that
the storeroom's bin card and the vendor's PO line disagree, which can be
the difference between restocking the right part and the wrong one.

This module therefore follows the person profile's
person_held_resolution.py pattern, not the facility side's publish.py pattern:
build_held_material_record() collects every non-blank value any cluster
member contributed for a field, tags each with its source system and a
named data owner, and returns all of them. Nothing is ever collapsed.

Unlike the person profile, no field held here is personally
identifying (this is spare-parts master data, not person data), so
erdq.pii's masking step does not apply; values are held in the clear. The
"never merge silently" discipline is the same, the reason is different:
there, masking-before-hold protects a person's privacy; here, holding
instead of voting protects against a planner trusting a majority-vote
description that happens to be wrong for this specific material.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# the named data owner a field's held value is attributed to, one per
# source system, the spareparts analog of a real MDM program's data-
# ownership assignment (a planner would route a disagreement to this
# named role, not to "the system")
SOURCE_DATA_OWNERS = {
    "storeroom_counts": "Storeroom Inventory Data Steward",
    "purchase_orders": "Procurement Data Steward",
    "equipment_bom": "Maintenance Engineering Data Owner",
}

# output field -> raw source column it is held from
HELD_FIELDS = [
    ("resolved_description", "description"),
    ("resolved_mfr_part_number", "mfr_part_number"),
    ("resolved_uom", "uom"),
]


@dataclass
class HeldValue:
    source_system: str
    data_owner: str
    record_id: str
    source_record_id: str
    value: object


@dataclass
class HeldMaterialRecord:
    cluster_id: str
    held_fields: dict = field(default_factory=dict)  # out_col -> list[HeldValue]
    member_record_ids: list = field(default_factory=list)


def _collect_held_values(members: list[dict], out_col: str, raw_col: str) -> list[HeldValue]:
    values = []
    for m in members:
        raw_value = m.get(raw_col)
        if raw_value in (None, ""):
            continue
        values.append(
            HeldValue(
                source_system=m["source_system"],
                data_owner=SOURCE_DATA_OWNERS[m["source_system"]],
                record_id=m["record_id"],
                source_record_id=m.get("source_record_id", ""),
                value=raw_value,
            )
        )
    return values


def build_held_material_record(cluster_id: str, members: list[dict]) -> HeldMaterialRecord:
    """members: raw spareparts source records (dicts) belonging to one
    predicted cluster.

    Invariant: every member with a non-blank value for a held field
    contributes exactly one HeldValue for it, no more, no fewer; a
    mismatch here is exactly the "silent merge" that the zero-silent-merge
    guarantee would be false for if it ever happened. Checked
    explicitly, the same induced-failure-tested discipline
    erdq/person_held_resolution.py's build_held_record uses (see
    tests/test_spareparts_held_resolution.py).
    """
    held_fields: dict[str, list[HeldValue]] = {}
    for out_col, raw_col in HELD_FIELDS:
        values = _collect_held_values(members, out_col, raw_col)
        expected = sum(1 for m in members if m.get(raw_col) not in (None, ""))
        if len(values) != expected:
            raise AssertionError(
                f"held-field count mismatch for {out_col}: {len(values)} held vs "
                f"{expected} non-blank source values, a value was silently dropped "
                "or merged between collection and hold"
            )
        held_fields[out_col] = values

    return HeldMaterialRecord(
        cluster_id=cluster_id,
        held_fields=held_fields,
        member_record_ids=[m["record_id"] for m in members],
    )


def has_disagreement(record: HeldMaterialRecord, out_col: str) -> bool:
    """True if the held values for out_col are not all identical. Reporting
    metadata only, never used to decide a winner, since nothing here is
    ever picked over another; it exists so a planner's review queue can be
    sorted by "actually disputed" versus "corroborated by every source
    that saw it", the identical role has_disagreement plays in
    erdq/person_held_resolution.py."""
    values = {hv.value for hv in record.held_fields.get(out_col, [])}
    return len(values) > 1


def held_coverage(records: list[HeldMaterialRecord]) -> dict:
    """For every held field, how many clusters have at least one held
    value for it, and of those, how many carry a genuine cross-source
    disagreement. The spareparts analog of erdq.person_held_resolution.held_coverage."""
    total = len(records)
    with_value = {out_col: 0 for out_col, _ in HELD_FIELDS}
    with_disagreement = {out_col: 0 for out_col, _ in HELD_FIELDS}
    for r in records:
        for out_col, _ in HELD_FIELDS:
            if r.held_fields.get(out_col):
                with_value[out_col] += 1
                if has_disagreement(r, out_col):
                    with_disagreement[out_col] += 1
    return {
        "total_clusters": total,
        "per_field": {
            out_col: {
                "with_value": with_value[out_col],
                "with_disagreement": with_disagreement[out_col],
            }
            for out_col, _ in HELD_FIELDS
        },
    }
