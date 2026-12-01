"""Unit tests for the normalization and similarity primitives the matcher
is built on. These are cheap, deterministic, and catch regressions in the
building blocks before they show up as a precision/recall drop that is
much harder to root-cause."""

from __future__ import annotations

from erdq import reference as ref
from erdq.normalize import normalize_capacity, normalize_name, parse_address
from erdq.similarity import score_pair


def test_parse_address_splits_number_name_type():
    number, name, type_code = parse_address("8665 Summit Ave")
    assert number == "8665"
    assert name == "Summit"
    assert type_code == "AVE"


def test_parse_address_handles_multi_word_street_name():
    number, name, type_code = parse_address("100 Cross Dock Blvd")
    assert number == "100"
    assert name == "Cross Dock"
    assert type_code == "BOU"  # "Blvd" maps to the canonical "Boulevard" code


def test_parse_address_unmapped_type_token_falls_back_to_first_three_chars():
    number, name, type_code = parse_address("100 Cross Dock Xyzzy")
    assert number == "100"
    assert name == "Cross Dock"
    assert type_code == "xyz"


def test_parse_address_empty_input_does_not_raise():
    assert parse_address("") == ("", "", "")
    assert parse_address(None) == ("", "", "")
    assert parse_address("12") == ("", "", "")


def test_normalize_name_strips_legal_suffix_and_punctuation():
    assert normalize_name("Falcon Warehouse LLC") == "falcon warehouse"
    assert normalize_name("Meridian Fulfillment Center, Inc.") == "meridian fulfillment center"


def test_normalize_name_empty_string():
    assert normalize_name("") == ""
    assert normalize_name(None) == ""


def test_normalize_capacity_converts_erp_sqm_to_sqft():
    sqft = normalize_capacity(100.0, "erp", "storage_capacity")
    assert abs(sqft - 100.0 * ref.SQFT_PER_SQM) < 1e-6


def test_normalize_capacity_leaves_wms_sqft_unchanged():
    sqft = normalize_capacity(50_000.0, "wms", "storage_capacity")
    assert sqft == 50_000.0


def test_normalize_capacity_converts_erp_kg_to_lbs():
    lbs = normalize_capacity(1000.0, "erp", "max_payload")
    assert abs(lbs - 1000.0 * ref.LBS_PER_KG) < 1e-6


def test_normalize_capacity_none_passthrough():
    assert normalize_capacity(None, "wms", "storage_capacity") is None


def _rec(**overrides):
    base = {
        "facility_name": "Falcon Warehouse LLC",
        "street_address": "100 Falcon Blvd",
        "_street_name": "Falcon",
        "city": "Denver",
        "state": "CO",
        "zip5": "80202",
        "storage_capacity": 50_000.0,
        "max_payload": 600_000.0,
        "source_system": "wms",
    }
    base.update(overrides)
    return base


def test_score_pair_identical_wms_records_scores_high():
    a = _rec()
    b = _rec()
    assert score_pair(a, b) > 95.0


def test_score_pair_state_mismatch_is_a_hard_veto():
    a = _rec(state="CO")
    b = _rec(state="TX")
    assert score_pair(a, b) == 0.0


def test_score_pair_cross_source_unit_conversion_still_matches():
    a = _rec(source_system="wms", storage_capacity=50_000.0, max_payload=600_000.0)
    b = _rec(
        source_system="erp",
        storage_capacity=50_000.0 * ref.SQM_PER_SQFT,
        max_payload=600_000.0 * ref.KG_PER_LBS,
        facility_name="Falcon Warehouse Corp",
    )
    assert score_pair(a, b) > 70.0


def test_score_pair_missing_zip_on_one_side_excludes_it_rather_than_zeroing():
    a = _rec(zip5="80202")
    b_with_zip_match = _rec(zip5="80202")
    b_missing_zip = _rec(zip5="")
    # a record with a matching zip should never score lower than an
    # otherwise-identical record with a missing zip
    assert score_pair(a, b_with_zip_match) >= score_pair(a, b_missing_zip)


def test_missing_text_scores_the_same_as_none_nan_or_empty():
    """Regression: under pandas 3 (and after a parquet round trip) a blanked
    text field is NaN, not "", and Spark hands the scorer None. The scorer
    crashed on NaN (`float has no attribute lower`); all three must score
    as "missing"."""
    import math

    base = {
        "source_system": "wms", "facility_name": "Harbor Logistics Hub LLC",
        "street_address": "120 Harbor Rd", "city": "Erie", "state": "PA",
        "zip5": "16501", "storage_capacity": 40_000.0, "max_payload": 500_000.0,
    }
    other = dict(base, source_system="insurance")
    scores = set()
    for missing in ("", None, float("nan")):
        a = dict(base, facility_name=missing, city=missing, zip5=missing, street_address=missing)
        scores.add(round(score_pair(a, other), 9))
    assert len(scores) == 1
    a = dict(base, storage_capacity=float("nan"))
    assert not math.isnan(score_pair(a, other))
    # a missing capacity is excluded and its weight redistributed, not scored as 0
    assert score_pair(a, other) == score_pair(dict(base, storage_capacity=None), other)
