"""Tests erdq/held_resolution.py: every disagreeing field is held, never
merged, and every personal identifier held is masked before it is ever
assigned to a HeldValue.
"""

from __future__ import annotations

import pytest

from erdq.held_resolution import (
    HELD_FIELDS,
    build_held_record,
    has_disagreement,
    held_coverage,
)


def _member(source_system, record_id, person_id, name="", phone="", date_of_birth=""):
    return {
        "source_system": source_system,
        "record_id": record_id,
        "person_id": person_id,
        "name": name,
        "phone": phone,
        "date_of_birth": date_of_birth,
    }


def test_disagreeing_names_are_both_held_not_merged():
    members = [
        _member("pos_loyalty", "OREC-001", "LOY-01", name="Tyler Harmon"),
        _member("case_mgmt", "OREC-002", "CASE-01", name="Harmon, Tylr"),  # a rushed-entry variant
    ]
    record = build_held_record("CLUSTER-1", members)
    names = record.held_fields["offender_name"]
    assert len(names) == 2
    assert {hv.source_system for hv in names} == {"pos_loyalty", "case_mgmt"}
    # both are masked ("Tyler Harmon" -> "T. H.", "Harmon, Tylr" -> "H., T.")
    for hv in names:
        assert "Tyler" not in hv.value
        assert "Tylr" not in hv.value
    assert has_disagreement(record, "offender_name")


def test_identically_formatted_agreeing_values_are_not_flagged_as_disagreement():
    members = [
        _member("pos_loyalty", "OREC-003", "LOY-02", phone="(555) 018-4471"),
        _member("pos_loyalty", "OREC-004", "LOY-08", phone="(555) 018-4471"),
    ]
    record = build_held_record("CLUSTER-2", members)
    phones = record.held_fields["offender_phone"]
    assert len(phones) == 2
    assert not has_disagreement(record, "offender_phone")


def test_cross_format_same_number_still_reads_as_disagreement():
    """A known, disclosed conservatism: has_disagreement compares masked
    values as strings, and mask_phone/mask_name preserve each source
    system's own punctuation and field-order convention, so the same real
    phone number in pos_loyalty's '(555) 018-4471' and return_auth's
    '555.018.4471' format masks to two different-looking strings
    ('(***) ***-4471' vs '***.***.4471') and is reported as a
    disagreement even though nothing about the underlying number actually
    disagreed. This is the correct fail-closed direction for an
    investigator queue (a spurious flag costs a look, a suppressed real
    disagreement costs a missed lead), and it is exercised here rather
    than left as an unstated limitation."""
    members = [
        _member("pos_loyalty", "OREC-003b", "LOY-02b", phone="(555) 018-4471"),
        _member("return_auth", "OREC-004b", "RA-02b", phone="555.018.4471"),
    ]
    record = build_held_record("CLUSTER-2b", members)
    assert has_disagreement(record, "offender_phone")


def test_blank_and_missing_values_contribute_no_held_value():
    members = [
        _member("eas_alarm", "OREC-005", "EAS-01", name="T HARMON"),  # no phone, no DOB
        _member("pos_loyalty", "OREC-006", "LOY-03", name="Tyler Harmon", phone="(555) 018-4471"),
    ]
    record = build_held_record("CLUSTER-3", members)
    assert len(record.held_fields["offender_name"]) == 2
    assert len(record.held_fields["offender_phone"]) == 1  # only pos_loyalty had one
    assert len(record.held_fields["offender_dob"]) == 0  # neither had one


def test_no_raw_personal_identifier_ever_reaches_a_held_value():
    """Every held value for the three personal-identifier fields must be
    the masked form, never the raw source value, checked directly against
    the exact raw strings passed in."""
    raw_name, raw_phone, raw_dob = "Tyler Harmon", "(555) 018-4471", "08/23/1994"
    members = [_member("pos_loyalty", "OREC-007", "LOY-04", name=raw_name, phone=raw_phone, date_of_birth=raw_dob)]
    record = build_held_record("CLUSTER-4", members)
    for out_col, _ in HELD_FIELDS:
        for hv in record.held_fields[out_col]:
            assert hv.value != raw_name
            assert hv.value != raw_phone
            assert hv.value != raw_dob


def test_held_value_count_invariant_is_reachable():
    """build_held_record raises AssertionError if a value were dropped
    between collection and hold. This is not dead code: monkeypatching
    the masker to silently drop every other value proves the assertion
    actually fires, the same induced-failure discipline
    tests/test_invariants.py uses for the facility side's row-count checks.
    """
    import erdq.held_resolution as hr

    original = hr._collect_held_values

    def _dropping(members, out_col, raw_col):
        values = original(members, out_col, raw_col)
        return values[:-1] if values else values  # silently drop one

    members = [
        _member("pos_loyalty", "OREC-008", "LOY-05", name="Tyler Harmon"),
        _member("case_mgmt", "OREC-009", "CASE-02", name="Harmon, Tyler"),
    ]
    hr._collect_held_values = _dropping
    try:
        with pytest.raises(AssertionError, match="held-field count mismatch"):
            build_held_record("CLUSTER-5", members)
    finally:
        hr._collect_held_values = original


def test_held_coverage_counts_disagreement_only_where_it_exists():
    members_a = [
        _member("pos_loyalty", "OREC-010", "LOY-06", name="Tyler Harmon"),
        _member("pos_loyalty", "OREC-011", "LOY-09", name="Tyler Harmon"),  # same feed, same format, agrees
    ]
    members_b = [
        _member("pos_loyalty", "OREC-012", "LOY-07", name="Brianna Castillo"),
        _member("case_mgmt", "OREC-013", "CASE-04", name="Castillo, Brianne"),  # different convention, disagrees
    ]
    records = [build_held_record("A", members_a), build_held_record("B", members_b)]
    coverage = held_coverage(records)
    assert coverage["total_clusters"] == 2
    assert coverage["per_field"]["offender_name"]["with_value"] == 2
    assert coverage["per_field"]["offender_name"]["with_disagreement"] == 1
