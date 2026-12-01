"""Builds published, governed entities from resolved clusters.

Entity resolution (matcher.py) tells you which source records describe
the same facility. This module answers the next question a data platform
actually gets asked: given a cluster of agreeing-but-not-identical source
records, what value does the published entity carry for each column, and
who said so? Every output column on a `PublishedEntity` carries a
`lineage` entry naming the exact (source_system, record_id, source_column)
triples that produced it, and every direct-identifier column is masked
through `erdq.pii` before it is ever assigned to `values`, so an unmasked
contact name or email is never constructed as an intermediate value that
could accidentally be published.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from erdq.normalize import normalize_capacity, normalize_name
from erdq.pii import mask_field

OUTPUT_COLUMNS = [
    "resolved_name",
    "resolved_street_address",
    "resolved_city",
    "resolved_state",
    "resolved_zip5",
    "resolved_storage_capacity_sqft",
    "resolved_max_payload_lbs",
    "resolved_contact_name",
    "resolved_contact_email",
    "resolved_contact_phone",
]

# which raw source column, and which contact column, each output column
# is derived from
_SOURCE_COLUMN = {
    "resolved_name": "facility_name",
    "resolved_street_address": "street_address",
    "resolved_city": "city",
    "resolved_state": "state",
    "resolved_zip5": "zip5",
    "resolved_storage_capacity_sqft": "storage_capacity",
    "resolved_max_payload_lbs": "max_payload",
    "resolved_contact_name": "contact_name",
    "resolved_contact_email": "contact_email",
    "resolved_contact_phone": "contact_phone",
}

# fixed reliability order used only to pick a single primary contact
# record when a cluster spans more than one source system (a resolved
# entity gets one published contact, not four)
SOURCE_PRIORITY = ["wms", "erp", "utility", "insurance"]


@dataclass
class LineageRef:
    source_system: str
    record_id: str
    source_column: str


@dataclass
class PublishedEntity:
    cluster_id: str
    values: dict = field(default_factory=dict)
    lineage: dict = field(default_factory=dict)  # output_column -> list[LineageRef]
    member_record_ids: list = field(default_factory=list)


def _mode_with_lineage(members: list[dict], raw_column: str, source_column: str):
    """Returns (chosen_value, [LineageRef...]) for the modal non-blank value
    of raw_column across members, normalized for comparison but reported
    as the winning member's original (unnormalized) value."""
    # NaN (a blank in a pandas 3 string column or after parquet) is blank too
    non_blank = [m for m in members if isinstance(m.get(raw_column), str) and m[raw_column] != ""]
    if not non_blank:
        return None, []
    keyed = Counter(normalize_name(str(m[raw_column])) if raw_column == "facility_name" else str(m[raw_column]).lower() for m in non_blank)
    winning_key, _ = keyed.most_common(1)[0]
    contributors = [
        m for m in non_blank
        if (normalize_name(str(m[raw_column])) if raw_column == "facility_name" else str(m[raw_column]).lower()) == winning_key
    ]
    chosen_value = contributors[0][raw_column]
    lineage = [
        LineageRef(source_system=m["source_system"], record_id=m["record_id"], source_column=source_column)
        for m in contributors
    ]
    return chosen_value, lineage


def _median_capacity_with_lineage(members: list[dict], field_name: str, source_column: str):
    """Normalizes field_name to canonical units per member's declared
    source-system unit, then returns (median, [LineageRef for every member
    whose normalized value fed the median])."""
    normalized = []
    for m in members:
        val = m.get(field_name)
        if val is None:
            continue
        nv = normalize_capacity(val, m["source_system"], field_name)
        if nv is not None:
            normalized.append((nv, m))
    if not normalized:
        return None, []
    normalized.sort(key=lambda t: t[0])
    n = len(normalized)
    median = normalized[n // 2][0] if n % 2 == 1 else (normalized[n // 2 - 1][0] + normalized[n // 2][0]) / 2.0
    lineage = [
        LineageRef(source_system=m["source_system"], record_id=m["record_id"], source_column=source_column)
        for _, m in normalized
    ]
    return median, lineage


def _primary_contact(members: list[dict], contacts_by_record_id: dict):
    """Picks one contact for the whole cluster, by fixed source priority."""
    by_source = {m["source_system"]: m for m in members}
    for source in SOURCE_PRIORITY:
        m = by_source.get(source)
        if m is not None and m["record_id"] in contacts_by_record_id:
            return m, contacts_by_record_id[m["record_id"]]
    for m in members:
        if m["record_id"] in contacts_by_record_id:
            return m, contacts_by_record_id[m["record_id"]]
    return None, None


def build_published_entity(
    cluster_id: str, members: list[dict], contacts_by_record_id: dict
) -> PublishedEntity:
    """members: raw source records (dicts) belonging to one predicted
    cluster. contacts_by_record_id: record_id -> {contact_name,
    contact_email, contact_phone}."""
    values: dict = {}
    lineage: dict = {}

    for out_col, raw_col in (
        ("resolved_name", "facility_name"),
        ("resolved_street_address", "street_address"),
        ("resolved_city", "city"),
        ("resolved_state", "state"),
        ("resolved_zip5", "zip5"),
    ):
        val, refs = _mode_with_lineage(members, raw_col, raw_col)
        values[out_col] = val
        lineage[out_col] = refs

    for out_col, field_name in (
        ("resolved_storage_capacity_sqft", "storage_capacity"),
        ("resolved_max_payload_lbs", "max_payload"),
    ):
        val, refs = _median_capacity_with_lineage(members, field_name, field_name)
        values[out_col] = val
        lineage[out_col] = refs

    contact_member, contact = _primary_contact(members, contacts_by_record_id)
    for out_col, contact_col in (
        ("resolved_contact_name", "contact_name"),
        ("resolved_contact_email", "contact_email"),
        ("resolved_contact_phone", "contact_phone"),
    ):
        if contact is None:
            values[out_col] = None
            lineage[out_col] = []
            continue
        raw_value = contact[contact_col]
        values[out_col] = mask_field(contact_col, raw_value)
        lineage[out_col] = [
            LineageRef(
                source_system=contact_member["source_system"],
                record_id=contact_member["record_id"],
                source_column=contact_col,
            )
        ]

    return PublishedEntity(
        cluster_id=cluster_id,
        values=values,
        lineage=lineage,
        member_record_ids=[m["record_id"] for m in members],
    )


def lineage_coverage(entities: list[PublishedEntity]) -> dict:
    """For every output column, the fraction of entities whose value for
    that column is backed by at least one lineage reference. A column with
    no value at all for an entity (e.g. every member's zip5 was blank) is
    counted separately, not as a coverage failure, since there is no
    source value to have carried lineage from."""
    total = len(entities)
    has_value = {c: 0 for c in OUTPUT_COLUMNS}
    has_lineage_when_value = {c: 0 for c in OUTPUT_COLUMNS}
    for e in entities:
        for c in OUTPUT_COLUMNS:
            if e.values.get(c) not in (None, ""):
                has_value[c] += 1
                if e.lineage.get(c):
                    has_lineage_when_value[c] += 1
    return {
        "total_entities": total,
        "per_column": {
            c: {
                "with_value": has_value[c],
                "with_lineage": has_lineage_when_value[c],
                "coverage_pct": (100.0 * has_lineage_when_value[c] / has_value[c]) if has_value[c] else 100.0,
            }
            for c in OUTPUT_COLUMNS
        },
    }
