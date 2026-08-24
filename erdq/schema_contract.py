"""The schema contract every incoming batch is checked against.

This is deliberately small and explicit: the same kind of data dictionary a
real integration team would keep for each of the four source feeds (column
names, logical types, and declared unit for the two numeric capacity
fields). Drift detection in `drift.py` never inspects source code to guess
what a batch "should" look like; it only ever compares a batch against this
contract, which is the point of a schema contract in the first place.
"""

from __future__ import annotations

from erdq import reference as ref

# column name -> logical type. "string" covers pandas object/string dtypes,
# "float" covers anything numeric (a plain int column still satisfies a
# float contract; the reverse does not hold).
CONTRACT_COLUMNS: dict[str, str] = {
    "facility_id": "string",
    "facility_name": "string",
    "street_address": "string",
    "city": "string",
    "state": "string",
    "zip5": "string",
    "storage_capacity": "float",
    "max_payload": "float",
    "entity_id": "string",
}

# the unit each source system's data dictionary declares for its two
# capacity columns; identical to erdq.reference.UNIT_CONVENTION, which
# sources.py uses to generate the data in the first place. Kept as its own
# name here because a contract and a generator convention are conceptually
# different things that happen to agree when nothing has drifted.
DECLARED_UNITS = ref.UNIT_CONVENTION

# Plausible value ranges in each candidate unit, generous enough to absorb
# every source's normal jitter and rounding (entities.py bounds storage at
# 5,000-800,000 sqft and payload at roughly storage*8..22 lbs; sources.py
# adds at most a few percent of multiplicative jitter or coarse rounding on
# top of that). A batch whose median falls outside the declared unit's
# range but inside the other unit's range is exactly a silent unit swap;
# a batch whose median falls outside both is some other, cruder corruption.
# These are batch-median bounds, not single-record bounds: entities.py
# draws storage/payload from a wide lognormal (5,000-800,000 sqft per
# entity), but the median of any 400+ record batch drawn from that
# population lands in a narrow band regardless of which source or seed
# drew it (measured empirically: roughly 32,500-40,300 sqft and
# 474,000-625,000 lbs across all four source builders). The two unit
# bands below are set wide enough to absorb that spread with margin,
# while staying far enough apart that a real cross-unit swap (a ~10.76x
# jump for area, a ~2.2x jump for weight) always lands cleanly in the
# other band rather than in the overlap of both.
CANONICAL_RANGES: dict[str, dict[str, tuple[float, float]]] = {
    "storage_capacity": {
        "sqft": (20_000.0, 55_000.0),
        "sqm": (1_500.0, 6_000.0),
    },
    "max_payload": {
        "lbs": (400_000.0, 700_000.0),
        "kg": (150_000.0, 350_000.0),
    },
}
