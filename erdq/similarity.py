"""Pairwise similarity scoring between two source records.

Deterministic, weighted rule scoring, not a trained classifier: every sub-
score is a documented, inspectable function of one field pair, which
keeps a false match traceable to the exact field that misled it (the
same audit requirement the rest of this portfolio holds financial-control
tools to).
"""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz import fuzz

from erdq.normalize import normalize_capacity, normalize_name

# numeric fields are scored 0..100 on a relative-error band; beyond this
# fraction of relative error the numeric score floors at 0
NUMERIC_TOLERANCE = 0.10

WEIGHTS = {
    "name": 0.30,
    "street_name": 0.20,
    "city": 0.10,
    "zip": 0.15,
    "capacity": 0.15,
    "payload": 0.10,
}
assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9

MATCH_THRESHOLD = 72.0


def _numeric_closeness(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    denom = max(abs(a), abs(b), 1.0)
    rel_err = abs(a - b) / denom
    return max(0.0, 100.0 * (1.0 - rel_err / NUMERIC_TOLERANCE))


@dataclass
class PairFeatures:
    state_match: bool
    name_score: float
    street_name_score: float
    city_score: float
    zip_score: float | None
    capacity_score: float | None
    payload_score: float | None


def compute_features(rec_a: dict, rec_b: dict) -> PairFeatures:
    state_match = rec_a["state"] == rec_b["state"]

    name_score = fuzz.token_sort_ratio(
        normalize_name(rec_a["facility_name"]), normalize_name(rec_b["facility_name"])
    )
    street_name_score = fuzz.ratio(
        (rec_a.get("_street_name") or "").lower(), (rec_b.get("_street_name") or "").lower()
    )
    city_score = fuzz.ratio(rec_a["city"].lower(), rec_b["city"].lower())

    zip_a, zip_b = rec_a.get("zip5") or "", rec_b.get("zip5") or ""
    zip_score = 100.0 if (zip_a and zip_b and zip_a == zip_b) else (None if not zip_a or not zip_b else 0.0)

    cap_a = normalize_capacity(rec_a["storage_capacity"], rec_a["source_system"], "storage_capacity")
    cap_b = normalize_capacity(rec_b["storage_capacity"], rec_b["source_system"], "storage_capacity")
    capacity_score = _numeric_closeness(cap_a, cap_b)

    pay_a = normalize_capacity(rec_a["max_payload"], rec_a["source_system"], "max_payload")
    pay_b = normalize_capacity(rec_b["max_payload"], rec_b["source_system"], "max_payload")
    payload_score = _numeric_closeness(pay_a, pay_b)

    return PairFeatures(
        state_match=state_match,
        name_score=name_score,
        street_name_score=street_name_score,
        city_score=city_score,
        zip_score=zip_score,
        capacity_score=capacity_score,
        payload_score=payload_score,
    )


def score_pair(rec_a: dict, rec_b: dict) -> float:
    """Returns a 0..100 match score. A state mismatch is a hard veto (0).

    Any sub-score that could not be computed (a missing zip on either
    side) is excluded from the weighted average and its weight
    redistributed proportionally across the remaining sub-scores, rather
    than silently counted as either a match or a mismatch.
    """
    f = compute_features(rec_a, rec_b)
    if not f.state_match:
        return 0.0

    parts = {
        "name": f.name_score,
        "street_name": f.street_name_score,
        "city": f.city_score,
        "zip": f.zip_score,
        "capacity": f.capacity_score,
        "payload": f.payload_score,
    }
    available = {k: v for k, v in parts.items() if v is not None}
    weight_total = sum(WEIGHTS[k] for k in available)
    if weight_total == 0:
        return 0.0
    return sum(WEIGHTS[k] * v for k, v in available.items()) / weight_total


def is_match(rec_a: dict, rec_b: dict, threshold: float = MATCH_THRESHOLD) -> bool:
    return score_pair(rec_a, rec_b) >= threshold
