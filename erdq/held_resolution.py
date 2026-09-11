"""Held-field resolution and publish logic for offender clusters.

Entity resolution (erdq/offender_matching.py) tells you which offender
platform-feed records describe the same person. Facility publish
(erdq/publish.py) answers "what single value does the published entity
carry for each column"; this module deliberately does not. For a facility,
picking a winning address or a modal name is a defensible business
decision. For a person under investigation, silently picking a winning
name, date of birth, or phone number would mean an investigator never
learns that the loyalty system and the case-management system disagree, an
outcome this extension's honest-framing rule (never guess, hold instead)
forbids.

build_held_record() therefore does the opposite of _mode_with_lineage:
instead of voting on a winner, it collects every non-blank value any
member record contributed for a field, tags each with its source system
and record ID, and returns all of them. Nothing is ever collapsed. Every
personal identifier (name, date of birth, phone) is masked via erdq.pii at
the point of collection, before it is ever assigned to a HeldValue, the
same "masked at the point of assignment, not after" discipline
publish.py's build_published_entity uses.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from erdq.pii import mask_field

# output field -> raw source column it is held from
HELD_FIELDS = [
    ("offender_name", "name"),
    ("offender_dob", "date_of_birth"),
    ("offender_phone", "phone"),
]


@dataclass
class HeldValue:
    source_system: str
    record_id: str
    source_person_id: str
    value: object  # masked for the three personal-identifier fields above


@dataclass
class HeldOffenderRecord:
    cluster_id: str
    held_fields: dict = field(default_factory=dict)  # out_col -> list[HeldValue]
    member_record_ids: list = field(default_factory=list)


def _collect_held_values(members: list[dict], out_col: str, raw_col: str) -> list[HeldValue]:
    values = []
    for m in members:
        raw_value = m.get(raw_col)
        if raw_value in (None, ""):
            continue
        masked_value = mask_field(out_col, raw_value)
        values.append(
            HeldValue(
                source_system=m["source_system"],
                record_id=m["record_id"],
                source_person_id=m.get("person_id", ""),
                value=masked_value,
            )
        )
    return values


def build_held_record(cluster_id: str, members: list[dict]) -> HeldOffenderRecord:
    """members: raw offender platform-feed records (dicts) belonging to one
    predicted cluster.

    Invariant: every member with a non-blank value for a held field
    contributes exactly one HeldValue for it, no more, no fewer. This is
    checked explicitly (not just hoped for) the same way drift.py and
    gates.py assert total_in == total_out rather than trusting pd.concat
    silently; see tests/test_held_resolution.py for the induced-failure
    test that proves this AssertionError is reachable, not dead code.
    """
    held_fields: dict[str, list[HeldValue]] = {}
    for out_col, raw_col in HELD_FIELDS:
        values = _collect_held_values(members, out_col, raw_col)
        expected = sum(1 for m in members if m.get(raw_col) not in (None, ""))
        if len(values) != expected:
            raise AssertionError(
                f"held-field count mismatch for {out_col}: {len(values)} held vs "
                f"{expected} non-blank source values, a value was dropped between "
                "collection and hold"
            )
        held_fields[out_col] = values

    return HeldOffenderRecord(
        cluster_id=cluster_id,
        held_fields=held_fields,
        member_record_ids=[m["record_id"] for m in members],
    )


def has_disagreement(record: HeldOffenderRecord, out_col: str) -> bool:
    """True if the held values for out_col are not all identical (compared
    post-mask, which is conservative: two raw values that mask to the same
    string are treated as agreeing). This is reporting metadata only, never
    used to decide which value to keep, since nothing here is ever kept
    over another; it exists so an investigator's queue can be sorted by
    "actually disputed" versus "corroborated by every source that saw it"."""
    values = {hv.value for hv in record.held_fields.get(out_col, [])}
    return len(values) > 1


def held_coverage(records: list[HeldOffenderRecord]) -> dict:
    """For every held field, how many clusters have at least one held value
    for it, and of those, how many carry a genuine cross-source
    disagreement. The person-side analog of erdq.publish.lineage_coverage,
    reporting "is there anything held" rather than "is there lineage"."""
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
