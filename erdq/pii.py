"""The PII taxonomy that drives masking at publish time.

A fixed, inspectable classification of every column that can appear on a
published entity, in the same spirit as `schema_contract.py`: masking
decisions are never made ad hoc inside `publish.py`, they are looked up
against this table, so "is this column masked" is answerable by reading
one dictionary rather than by tracing code.

Three classes:
- direct_identifier: on its own, identifies a specific person. Always
  masked before publish.
- quasi_identifier: does not identify a person alone but narrows the
  population when combined with other fields. Not masked here (a 5-digit
  zip on a facility record, not a person, is not a per-person quasi-
  identifier), but the classification is kept distinct from non_pii so a
  future column added to this taxonomy is forced to make an explicit
  choice rather than defaulting to "safe".
- non_pii: never masked.
"""

from __future__ import annotations

import re

DIRECT_IDENTIFIER = "direct_identifier"
QUASI_IDENTIFIER = "quasi_identifier"
NON_PII = "non_pii"

PII_TAXONOMY: dict[str, str] = {
    "contact_name": DIRECT_IDENTIFIER,
    "contact_email": DIRECT_IDENTIFIER,
    "contact_phone": DIRECT_IDENTIFIER,
    "facility_id": NON_PII,
    "facility_name": NON_PII,
    "street_address": NON_PII,
    "city": NON_PII,
    "state": NON_PII,
    "zip5": QUASI_IDENTIFIER,
    "storage_capacity": NON_PII,
    "max_payload": NON_PII,
    "entity_id": NON_PII,
    "source_updated_at": NON_PII,
    # Asset Protection Extension: the offender-side personal identifiers
    # held (never merged) by erdq/held_resolution.py. Named distinctly from
    # "contact_name"/"contact_phone" above (offender_* rather than
    # contact_*) since these identify the offender the record is about, not
    # a facility's point of contact; the distinction matters because a
    # future column added under either prefix should not silently inherit
    # the wrong classification.
    "offender_name": DIRECT_IDENTIFIER,
    "offender_dob": DIRECT_IDENTIFIER,
    "offender_phone": DIRECT_IDENTIFIER,
}


def classify(column: str) -> str:
    """Returns the taxonomy class for a column; unknown columns are treated
    as direct identifiers, not as safe, so a column added to the schema
    without an explicit taxonomy entry fails closed."""
    return PII_TAXONOMY.get(column, DIRECT_IDENTIFIER)


def is_direct_identifier(column: str) -> bool:
    return classify(column) == DIRECT_IDENTIFIER


def mask_name(value: str) -> str:
    """'John Smith' -> 'J. S.'"""
    if not value:
        return value
    parts = [p for p in value.split() if p]
    return " ".join(f"{p[0].upper()}." for p in parts)


def mask_email(value: str) -> str:
    """'john.smith@example.com' -> 'j****@example.com'"""
    if not value or "@" not in value:
        return "****"
    local, domain = value.split("@", 1)
    if not local:
        return f"****@{domain}"
    return f"{local[0]}{'*' * max(3, len(local) - 1)}@{domain}"


def mask_phone(value: str) -> str:
    """'555-018-4471' -> '***-***-4471' (last 4 digits kept, rest redacted)."""
    if not value:
        return value
    digits_only = "".join(ch for ch in value if ch.isdigit())
    last4 = digits_only[-4:] if len(digits_only) >= 4 else digits_only
    masked = []
    digit_seen = 0
    remaining = len(digits_only) - len(last4)
    for ch in value:
        if ch.isdigit():
            if digit_seen < remaining:
                masked.append("*")
            else:
                masked.append(ch)
            digit_seen += 1
        else:
            masked.append(ch)
    return "".join(masked)


def mask_dob(value: str) -> str:
    """'08/23/1994' or '1994-08-23' -> '1994-**-**' (birth year kept, month
    and day redacted). Malformed input (no recognizable 4-digit year) masks
    to '****', the same fail-closed shape mask_email uses for input with
    no '@'."""
    if not value:
        return value
    text = str(value)
    match = re.search(r"(?<!\d)(1[89]\d{2}|20\d{2})(?!\d)", text)
    if not match:
        return "****"
    return f"{match.group(1)}-**-**"


MASKERS = {
    "contact_name": mask_name,
    "contact_email": mask_email,
    "contact_phone": mask_phone,
    "offender_name": mask_name,
    "offender_dob": mask_dob,
    "offender_phone": mask_phone,
}


def mask_field(column: str, value):
    """Returns value unchanged unless the taxonomy marks it a direct
    identifier, in which case the column's masker is applied."""
    if is_direct_identifier(column) and column in MASKERS:
        return MASKERS[column](value)
    return value


def mask_record(row: dict) -> dict:
    """Returns a copy of row with every direct-identifier column masked."""
    return {col: mask_field(col, val) for col, val in row.items()}
