"""The schema contract every incoming person source-feed batch is
checked against, the person-side analog of erdq/schema_contract.py.

Every one of the four feeds is expected to ship the same six columns
(person_id, name, phone, date_of_birth, reported_age, entity_id), even
though a given feed legitimately leaves several of them blank (survey
never populates phone or date_of_birth; that is a declared, structural
absence, not a drift violation). Drift detection only ever compares a
batch against this contract, never against source code, the same
discipline schema_contract.py holds itself to.
"""

from __future__ import annotations

from erdq.person import DECLARED_AGE_UNIT

CONTRACT_COLUMNS: dict[str, str] = {
    "person_id": "string",
    "name": "string",
    "phone": "string",
    "date_of_birth": "string",
    "reported_age": "float",
    "entity_id": "string",
}

# the age convention each source feed's data dictionary declares; kept as
# its own name (rather than importing erdq.person.DECLARED_AGE_UNIT and
# calling it done) for the same reason schema_contract.py keeps DECLARED_UNITS
# distinct from erdq.reference.UNIT_CONVENTION: a contract and a generator
# convention are conceptually different things that happen to agree when
# nothing has drifted.
DECLARED_AGE_UNIT = dict(DECLARED_AGE_UNIT)

# batch-median bounds for reported_age, in each candidate unit. Unlike the
# facility side's storage_capacity/max_payload (where sqft and sqm ranges
# overlapped and had to be re-derived empirically, see DESIGN.md's
# schema-drift findings), age-in-years (18-85) and birth-year
# (1941-2008) are different orders of magnitude and do not overlap even
# before adding this margin; the margin below is generous room for a
# 400-record batch's median to land in, not a fix for a discovered bug.
CANONICAL_AGE_RANGES: dict[str, dict[str, tuple[float, float]]] = {
    "reported_age": {
        "age_years": (30.0, 75.0),
        "birth_year": (1951.0, 1996.0),
    },
}
