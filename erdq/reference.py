"""Fixed lookup tables shared by generation, matching and drift detection.

Nothing in this module is randomized; every table here is the ground truth
the rest of the package is checked against.
"""

from __future__ import annotations

# 20 US states, enough spread that blocking on state has real selectivity
# without needing all 50.
STATES = [
    "AL", "AZ", "CA", "CO", "FL", "GA", "IL", "IN", "KY", "MA",
    "MI", "MN", "MO", "NC", "NJ", "NY", "OH", "PA", "TX", "WA",
]

CITIES_BY_STATE = {
    "AL": ["Birmingham", "Huntsville", "Mobile"],
    "AZ": ["Phoenix", "Tucson", "Mesa"],
    "CA": ["Fresno", "Ontario", "Stockton"],
    "CO": ["Denver", "Aurora", "Pueblo"],
    "FL": ["Tampa", "Jacksonville", "Orlando"],
    "GA": ["Savannah", "Macon", "Augusta"],
    "IL": ["Joliet", "Rockford", "Peoria"],
    "IN": ["Indianapolis", "Fort Wayne", "Evansville"],
    "KY": ["Louisville", "Lexington", "Bowling Green"],
    "MA": ["Worcester", "Springfield", "Lowell"],
    "MI": ["Grand Rapids", "Lansing", "Flint"],
    "MN": ["Duluth", "Rochester", "Mankato"],
    "MO": ["Springfield", "Columbia", "St. Joseph"],
    "NC": ["Charlotte", "Greensboro", "Durham"],
    "NJ": ["Newark", "Trenton", "Camden"],
    "NY": ["Buffalo", "Rochester", "Syracuse"],
    "OH": ["Columbus", "Toledo", "Akron"],
    "PA": ["Allentown", "Erie", "Reading"],
    "TX": ["Laredo", "Waco", "Amarillo"],
    "WA": ["Spokane", "Tacoma", "Everett"],
}

STREET_NAMES = [
    "Meridian", "Falcon", "Commerce", "Harbor", "Industrial", "Enterprise",
    "Freight", "Union", "Depot", "Gateway", "Summit", "Cargo", "Junction",
    "Terminal", "Pioneer", "Corridor", "Anchor", "Beacon", "Crossroads",
    "Overland",
]

# canonical full name -> the abbreviations different systems use for it
STREET_TYPE_VARIANTS = {
    "Street": ["St", "St."],
    "Avenue": ["Ave", "Ave."],
    "Boulevard": ["Blvd", "Blvd."],
    "Road": ["Rd", "Rd."],
    "Drive": ["Dr", "Dr."],
    "Parkway": ["Pkwy", "Pkwy."],
    "Way": ["Wy", "Way"],
    "Lane": ["Ln", "Ln."],
}
STREET_TYPES_CANONICAL = list(STREET_TYPE_VARIANTS.keys())

FACILITY_NOUNS = [
    "Distribution Center", "Fulfillment Center", "Logistics Hub",
    "Storage Facility", "Warehouse", "Cross-Dock Terminal",
    "Regional DC", "Supply Depot",
]

# legal-entity suffix -> variant strings different systems render it as
LEGAL_SUFFIX_VARIANTS = {
    "LLC": ["LLC", "L.L.C.", "Llc"],
    "Corp": ["Corp", "Corp.", "Corporation"],
    "Inc": ["Inc", "Inc.", "Incorporated"],
    "Ltd": ["Ltd", "Ltd.", "Limited"],
}
LEGAL_SUFFIXES = list(LEGAL_SUFFIX_VARIANTS.keys())

# unit conversion factors, exact, used both to corrupt data on generation
# and to normalize it back during matching / drift detection
SQFT_PER_SQM = 10.7639
SQM_PER_SQFT = 1.0 / SQFT_PER_SQM
LBS_PER_KG = 2.20462
KG_PER_LBS = 1.0 / LBS_PER_KG

# character confusions an OCR pass on scanned paper facility records makes;
# used only to corrupt the ERP source's addresses, one character class at a
# time so the corruption stays plausible (a real OCR engine does not turn
# every character in a string into noise)
OCR_CONFUSIONS = {
    "O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "B": "8",
    "rn": "m", "cl": "d", "vv": "w",
}

SOURCE_SYSTEMS = ["wms", "erp", "utility", "insurance"]

# per-system record counts, fixed so the total is exactly 200,000
SOURCE_RECORD_COUNTS = {
    "wms": 70_000,
    "erp": 60_000,
    "utility": 40_000,
    "insurance": 30_000,
}
assert sum(SOURCE_RECORD_COUNTS.values()) == 200_000

N_ENTITIES = 50_000

# the unit convention each source system's data dictionary documents for
# its two capacity columns; this is metadata the matcher is allowed to
# know (it is how a real integration team would read these fields), not
# something it has to infer blind
UNIT_CONVENTION = {
    "wms": {"storage_capacity": "sqft", "max_payload": "lbs"},
    "erp": {"storage_capacity": "sqm", "max_payload": "kg"},
    "utility": {"storage_capacity": "sqft", "max_payload": "lbs"},
    "insurance": {"storage_capacity": "sqft", "max_payload": "lbs"},
}
