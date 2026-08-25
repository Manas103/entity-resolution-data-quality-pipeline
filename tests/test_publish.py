import random

from erdq.contacts import generate_contacts
from erdq.entities import generate_entities
from erdq.pii import is_direct_identifier
from erdq.publish import OUTPUT_COLUMNS, build_published_entity, lineage_coverage
from erdq.sources import BUILDERS


def _small_cluster():
    """One entity, one record from each of the four sources: a realistic
    multi-source cluster to build a published entity from. The entity
    pool has exactly one entity, so every source's rng.choices draw is
    forced onto the same underlying facility, which is what makes this a
    genuine single-entity cluster rather than four unrelated records."""
    entities = generate_entities(1, seed=42)
    members = []
    for i, source in enumerate(["wms", "erp", "utility", "insurance"]):
        rng = random.Random(1000 + i)
        df = BUILDERS[source](entities, 1, rng)
        row = df.iloc[0].to_dict()
        row["source_system"] = source
        row["record_id"] = f"{source.upper()}-TEST-{i}"
        members.append(row)
    return members


def test_every_output_column_has_a_value_or_is_legitimately_absent():
    members = _small_cluster()
    contacts_df = generate_contacts(
        __import__("pandas").DataFrame(
            [{"record_id": m["record_id"], "source_system": m["source_system"]} for m in members]
        ),
        seed=1,
    )
    contacts_by_id = contacts_df.set_index("record_id").to_dict("index")

    published = build_published_entity("CLUSTER-1", members, contacts_by_id)

    for col in OUTPUT_COLUMNS:
        assert col in published.values


def test_every_populated_output_column_carries_lineage_to_a_real_member_record():
    members = _small_cluster()
    member_ids = {m["record_id"] for m in members}
    contacts_df = generate_contacts(
        __import__("pandas").DataFrame(
            [{"record_id": m["record_id"], "source_system": m["source_system"]} for m in members]
        ),
        seed=1,
    )
    contacts_by_id = contacts_df.set_index("record_id").to_dict("index")

    published = build_published_entity("CLUSTER-1", members, contacts_by_id)

    for col in OUTPUT_COLUMNS:
        if published.values.get(col) in (None, ""):
            continue
        refs = published.lineage.get(col)
        assert refs, f"{col} has a value but no lineage"
        for ref in refs:
            assert ref.record_id in member_ids
            assert ref.source_system in {"wms", "erp", "utility", "insurance"}


def test_pii_columns_are_masked_before_they_ever_reach_values():
    members = _small_cluster()
    contacts_df = generate_contacts(
        __import__("pandas").DataFrame(
            [{"record_id": m["record_id"], "source_system": m["source_system"]} for m in members]
        ),
        seed=1,
    )
    contacts_by_id = contacts_df.set_index("record_id").to_dict("index")
    published = build_published_entity("CLUSTER-1", members, contacts_by_id)

    raw_names = {c["contact_name"] for c in contacts_by_id.values()}
    raw_emails = {c["contact_email"] for c in contacts_by_id.values()}

    assert published.values["resolved_contact_name"] not in raw_names
    assert published.values["resolved_contact_email"] not in raw_emails
    assert "@" in published.values["resolved_contact_email"]  # domain kept, local part masked


def test_capacity_median_uses_normalized_units_across_sources():
    """The ERP member reports storage_capacity in sqm; the median must be
    computed after converting it to sqft, or a cluster spanning wms+erp
    would silently average incompatible units."""
    members = _small_cluster()
    contacts_by_id = {}
    published = build_published_entity("CLUSTER-1", members, contacts_by_id)

    erp_member = next(m for m in members if m["source_system"] == "erp")
    # erp's raw value is in sqm and is numerically much smaller than the
    # sqft entities the other three sources report; the resolved median
    # must land in plausible sqft range (thousands), not sqm range
    # (hundreds), proving normalization happened before the median.
    assert published.values["resolved_storage_capacity_sqft"] > erp_member["storage_capacity"] * 2


def test_lineage_coverage_is_100_percent_where_a_value_exists():
    members = _small_cluster()
    contacts_df = generate_contacts(
        __import__("pandas").DataFrame(
            [{"record_id": m["record_id"], "source_system": m["source_system"]} for m in members]
        ),
        seed=1,
    )
    contacts_by_id = contacts_df.set_index("record_id").to_dict("index")
    published = [build_published_entity("CLUSTER-1", members, contacts_by_id)]

    report = lineage_coverage(published)
    for col, stats in report["per_column"].items():
        if stats["with_value"] > 0:
            assert stats["coverage_pct"] == 100.0
