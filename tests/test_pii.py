from erdq import pii


def test_taxonomy_classifies_contact_fields_as_direct_identifiers():
    assert pii.classify("contact_name") == pii.DIRECT_IDENTIFIER
    assert pii.classify("contact_email") == pii.DIRECT_IDENTIFIER
    assert pii.classify("contact_phone") == pii.DIRECT_IDENTIFIER


def test_taxonomy_classifies_facility_fields_as_non_pii():
    for col in ["facility_id", "facility_name", "street_address", "city", "state",
                "storage_capacity", "max_payload", "entity_id"]:
        assert pii.classify(col) == pii.NON_PII


def test_zip_is_quasi_identifier_not_masked():
    assert pii.classify("zip5") == pii.QUASI_IDENTIFIER
    assert pii.mask_field("zip5", "60601") == "60601"


def test_unknown_column_fails_closed_as_direct_identifier():
    assert pii.classify("some_new_column_nobody_taxonomized") == pii.DIRECT_IDENTIFIER


def test_mask_name():
    assert pii.mask_name("John Smith") == "J. S."
    assert pii.mask_name("") == ""


def test_mask_email_keeps_domain_redacts_local_part():
    masked = pii.mask_email("john.smith@acme-utility.com")
    assert masked.endswith("@acme-utility.com")
    assert "john.smith" not in masked
    assert masked.startswith("j")


def test_mask_email_malformed_input():
    assert pii.mask_email("") == "****"
    assert pii.mask_email("not-an-email") == "****"


def test_mask_phone_keeps_last_four_digits_only():
    masked = pii.mask_phone("555-018-4471")
    assert masked.endswith("4471")
    assert "555" not in masked
    assert "018" not in masked


def test_mask_field_leaves_non_pii_untouched():
    assert pii.mask_field("facility_name", "Meridian Distribution Center LLC") == "Meridian Distribution Center LLC"


def test_mask_record_masks_only_direct_identifiers():
    row = {
        "facility_name": "Falcon Storage Facility",
        "contact_name": "Maria Garcia",
        "contact_email": "maria.garcia@opslink-wms.com",
        "contact_phone": "555-018-4471",
    }
    masked = pii.mask_record(row)
    assert masked["facility_name"] == row["facility_name"]
    assert masked["contact_name"] == "M. G."
    assert "maria.garcia" not in masked["contact_email"]
    assert "555-018" not in masked["contact_phone"]
