"""Normalization shared by blocking and similarity scoring.

Every function here is deterministic and side-effect free: given a raw
record field, produce a canonical form the matcher (or the blocker) can
compare across sources. Unit normalization uses the same conversion
factors `sources.py` used to corrupt the data in the first place, which
is exactly the property that makes the round trip checkable.
"""

from __future__ import annotations

import re

import jellyfish

from erdq import reference as ref

_STREET_TYPE_LOOKUP: dict[str, str] = {}
for canonical, variants in ref.STREET_TYPE_VARIANTS.items():
    code = canonical[:3].upper()
    _STREET_TYPE_LOOKUP[canonical.lower()] = code
    for v in variants:
        _STREET_TYPE_LOOKUP[v.lower().rstrip(".")] = code

_LEGAL_SUFFIX_LOOKUP: set[str] = set()
for canonical, variants in ref.LEGAL_SUFFIX_VARIANTS.items():
    _LEGAL_SUFFIX_LOOKUP.add(canonical.lower())
    for v in variants:
        _LEGAL_SUFFIX_LOOKUP.add(v.lower().rstrip("."))

_NOUN_TO_SHORT = {
    "distribution center": "dc",
    "fulfillment center": "fc",
    "logistics hub": "hub",
    "storage facility": "storage",
    "warehouse": "warehouse",
    "cross-dock terminal": "xdock",
    "regional dc": "rdc",
    "supply depot": "depot",
}


def parse_address(address: str) -> tuple[str, str, str]:
    """Splits '123 Falcon Blvd' into (street_number, street_name, street_type_code).

    Returns empty strings for parts that cannot be parsed (e.g. an empty
    or malformed address), rather than raising, since malformed input is
    exactly what this pipeline has to tolerate.
    """
    if not address or not isinstance(address, str):
        return "", "", ""
    parts = address.strip().split()
    if len(parts) < 3:
        return "", "", ""
    number = parts[0]
    type_token = parts[-1].lower().rstrip(".")
    street_type_code = _STREET_TYPE_LOOKUP.get(type_token, type_token[:3])
    street_name = " ".join(parts[1:-1])
    return number, street_name, street_type_code


def alpha_only(text: str) -> str:
    return re.sub(r"[^A-Za-z]", "", text or "")


def soundex_safe(text: str) -> str:
    """jellyfish.soundex on the alphabetic content only; '' if nothing alphabetic remains."""
    a = alpha_only(text)
    if not a:
        return ""
    try:
        return jellyfish.soundex(a)
    except Exception:
        return ""


def text_or_empty(value) -> str:
    """The value if it is a string, else "".

    A blank text field arrives as "" from an object-dtype column but as NaN
    (a float) from a pandas 3 string column or after a parquet round trip,
    and as None from Spark. All three mean "missing" and must score the same.
    """
    return value if isinstance(value, str) else ""


def normalize_name(name: str) -> str:
    """Strips legal suffixes and punctuation, lowercases, expands nothing.

    Used for similarity scoring, not blocking (facility_name corruption in
    the utility source is too heavy to block on reliably).
    """
    if not isinstance(name, str) or not name:
        return ""
    n = name.lower()
    n = re.sub(r"[^a-z0-9#\s]", " ", n)
    tokens = [t for t in n.split() if t not in _LEGAL_SUFFIX_LOOKUP]
    return " ".join(tokens).strip()


def normalize_capacity(value: float, source_system: str, field: str) -> float | None:
    """Converts storage_capacity / max_payload to the canonical unit (sqft / lbs)."""
    if value is None or value != value:  # None or NaN: unavailable, not zero
        return None
    unit = ref.UNIT_CONVENTION[source_system][field]
    if field == "storage_capacity":
        return value * ref.SQFT_PER_SQM if unit == "sqm" else value
    if field == "max_payload":
        return value * ref.LBS_PER_KG if unit == "kg" else value
    raise ValueError(f"unknown field {field}")
