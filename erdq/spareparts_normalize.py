"""Normalization shared by spare-parts blocking and similarity scoring.

Mirrors erdq/normalize.py's and erdq/offender_normalize.py's role: small,
deterministic, side-effect-free functions that turn a raw source-feed
field into a canonical form the matcher can compare across the three
spare-parts source systems.

The part-number functions are the one piece of this module that is not a
straightforward lowercase-and-strip: the four manufacturer part-number
conventions (see erdq/spareparts.py) disagree on separators, case, field
order, and, for the storeroom-legacy convention, whether the revision code
is carried at all. Exact-string equality after separator-stripping is not
enough (see the README's "Revision-tolerant part-number matching, not
exact-string equality" design deep-dive); part_number_match_score() is
deliberately a graded score, not a boolean.
"""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from erdq.spareparts import ABBREVIATIONS, MANUFACTURERS

_EXPANSIONS = {abbr: full for full, abbr in ABBREVIATIONS.items()}
_DIGITS_RE = re.compile(r"\d{3,6}")
_REVISION_RE = re.compile(r"([A-D]\d)\b")


def expand_abbreviations(text: str) -> str:
    """Reverses the storeroom/PO description corruption (full word ->
    abbreviation) so a corrupted description can be compared fairly
    against an uncorrupted one. Token-boundary replacement, not a bare
    substring swap, so e.g. "SL" never matches inside a word it is not a
    standalone abbreviation for."""
    if not text:
        return ""
    tokens = re.split(r"(\W+)", text)
    return "".join(_EXPANSIONS.get(t.upper(), t) if t.isalpha() else t for t in tokens)


def normalize_description(text: str | None) -> str:
    if not text:
        return ""
    expanded = expand_abbreviations(text)
    lowered = re.sub(r"[^a-z0-9\s]", " ", expanded.lower())
    return " ".join(lowered.split())


def extract_manufacturer_code(raw: str | None) -> str:
    """Scans for one of the known 3-letter manufacturer codes anywhere in
    the raw part number, case-insensitively. More reliable than the
    separate free-text manufacturer column, which every source frequently
    leaves blank (see erdq/spareparts.py's builders): the manufacturer
    code is embedded in all four part-number conventions by construction.
    """
    if not raw:
        return ""
    text = str(raw).upper()
    for code in MANUFACTURERS:
        if code in text:
            return code
    return ""


def extract_part_digits(raw: str | None) -> str:
    """Returns the part number's numeric core with leading zeros stripped,
    so '04821' (canonical/BOM) and '4821' (a rare digit-drop corruption)
    normalize to the same key. '' if no digit run of 3-6 digits is found.
    """
    if not raw:
        return ""
    match = _DIGITS_RE.search(str(raw))
    if not match:
        return ""
    return str(int(match.group()))


def extract_revision(raw: str | None) -> str:
    """Returns the single-letter-plus-digit revision code if present ('A3'),
    '' otherwise. The storeroom-legacy convention never carries one."""
    if not raw:
        return ""
    match = _REVISION_RE.search(str(raw).upper())
    return match.group(1) if match else ""


def part_number_match_score(raw_a: str | None, raw_b: str | None) -> float | None:
    """Graded 0..100 part-number match score. None if either side has no
    extractable digit run (nothing to compare).

    Equal digit runs score at least 95, regardless of whether a revision
    is present or matches: in this domain, two rows naming the same base
    catalog number are the same resolved material even when one source
    (storeroom-legacy) never captured a revision at all, or the revisions
    genuinely differ (a part gets re-stocked after a running change). A
    mismatched digit run falls back to a fuzzy ratio over the normalized
    full string, since the digit run itself is occasionally corrupted
    (rare OCR/transposition noise; see erdq/spareparts.py), rather than an
    automatic 0.
    """
    digits_a, digits_b = extract_part_digits(raw_a), extract_part_digits(raw_b)
    if not digits_a or not digits_b:
        return None
    if digits_a == digits_b:
        rev_a, rev_b = extract_revision(raw_a), extract_revision(raw_b)
        if rev_a and rev_b:
            return 100.0 if rev_a == rev_b else 85.0
        return 95.0
    norm_a = re.sub(r"[^A-Z0-9]", "", str(raw_a).upper())
    norm_b = re.sub(r"[^A-Z0-9]", "", str(raw_b).upper())
    return float(fuzz.ratio(norm_a, norm_b))


def normalize_quantity_to_each(quantity: float | None, uom: str | None, pack_size: int) -> float | None:
    """Converts a quantity reported in a pack unit (BX, CS) back to an
    each-equivalent, the spare-parts analog of erdq.normalize.normalize_capacity.
    Not used by similarity scoring (on-hand/order/BOM quantities describe
    stock level, not material identity, so they carry no matching signal),
    but used by the held-field reconciliation layer when reporting a
    quantity-bearing field.
    """
    if quantity is None:
        return None
    if uom == "EA":
        return quantity
    return quantity * pack_size
