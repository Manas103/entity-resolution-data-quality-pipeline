"""Normalization shared by offender blocking and similarity scoring.

Mirrors erdq/normalize.py's role for the facility side: deterministic,
side-effect-free functions that turn a raw platform-feed field into a
canonical form the matcher can compare across sources. normalize_name is
reused directly from erdq.normalize rather than reimplemented, since a
person's name and a facility's name need the identical treatment
(lowercase, strip punctuation, drop a small stopword set); the legal-suffix
stopword list it strips is simply never present in a person's name, so
reuse costs nothing.
"""

from __future__ import annotations

import re
from datetime import date

from erdq.normalize import normalize_name, soundex_safe  # noqa: F401  (re-exported for callers)
from erdq.offender import AGE_REFERENCE_DATE, DECLARED_AGE_UNIT


def normalize_phone(value: str | None) -> str:
    """Strips every non-digit character. '' for missing/blank input."""
    if not value:
        return ""
    return re.sub(r"\D", "", str(value))


def parse_dob(value: str | None) -> date | None:
    """Parses 'MM/DD/YYYY' or 'YYYY-MM-DD'; None for missing or malformed input."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    for fmt_parts in (("/", 3, "mdy"), ("-", 3, "ymd")):
        sep, expected_parts, order = fmt_parts
        parts = text.split(sep)
        if len(parts) != expected_parts:
            continue
        try:
            nums = [int(p) for p in parts]
        except ValueError:
            continue
        try:
            if order == "mdy":
                month, day, year = nums
            else:
                year, month, day = nums
            return date(year, month, day)
        except ValueError:
            continue
    return None


def extract_last_name(name: str | None) -> str:
    """Works across every feed's name convention: 'Last, First' (case_mgmt),
    'First Last' (pos_loyalty, return_auth), 'F LAST' or 'LAST' (eas_alarm),
    using one structural rule (comma means the part before it is the last
    name, otherwise the final whitespace-separated token is) rather than a
    different rule per source."""
    if not name or not isinstance(name, str):
        return ""
    if "," in name:
        return name.split(",", 1)[0].strip()
    tokens = name.split()
    return tokens[-1] if tokens else ""


def extract_first_initial(name: str | None) -> str:
    """Companion to extract_last_name; '' when no first-name signal exists
    at all (eas_alarm's last-name-only records), never guessed."""
    if not name or not isinstance(name, str):
        return ""
    if "," in name:
        parts = name.split(",", 1)
        first_part = parts[1].strip() if len(parts) > 1 else ""
        return first_part[0].upper() if first_part else ""
    tokens = name.split()
    if len(tokens) >= 2 and tokens[0]:
        return tokens[0][0].upper()
    return ""


def normalize_age(value: float | None, source_system: str) -> int | None:
    """Converts a platform feed's reported_age figure to an estimated birth
    year, using the unit that source declares (age_years or birth_year),
    the same role normalize_capacity plays for storage_capacity/max_payload."""
    if value is None:
        return None
    try:
        if value != value:  # NaN check without importing pandas here
            return None
    except TypeError:
        pass
    unit = DECLARED_AGE_UNIT.get(source_system)
    if unit is None:
        return None
    if unit == "age_years":
        return AGE_REFERENCE_DATE.year - int(round(float(value)))
    if unit == "birth_year":
        return int(round(float(value)))
    raise ValueError(f"unknown age unit {unit}")
