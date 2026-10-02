"""Blocking, similarity scoring, and clustering for spare-parts material
records.

Adapts the facility side's blocking.py/similarity.py/matcher.py pattern
(and the offender extension's offender_matching.py adaptation of it) to
material fields: part number, description, and unit price instead of
address, name, and capacity. Clustering reuses erdq.matcher.UnionFind
directly, unmodified, the same reuse offender_matching.py makes, since
union-find over a record_id set has nothing domain-specific about it.
Blocking and similarity are new, because the candidate keys and the
sub-scores are genuinely spare-parts fields.

Two blocking passes, unioned, the same "two cheap, high-selectivity
passes" shape the facility side settled on:

1. manufacturer code (extracted from the part number, not the often-blank
   free-text manufacturer column) + the part number's numeric digit core.
   High selectivity: roughly 8 manufacturers x up to 100,000 digit values
   against 15,000 true materials leaves almost no incidental collisions.
2. manufacturer code + soundex of the first normalized description word.
   A fallback for the rare case where pass 1's digit core was itself
   corrupted (a small, deliberate transposition/OCR noise rate; see
   erdq/spareparts.py), the identical role the facility side's
   street-number pass plays as a second avenue into the same record.
"""

from __future__ import annotations

import duckdb
import pandas as pd
from rapidfuzz import fuzz

from erdq.matcher import UnionFind
from erdq.normalize import soundex_safe
from erdq.spareparts_normalize import (
    extract_manufacturer_code,
    extract_part_digits,
    normalize_description,
    part_number_match_score,
)

WEIGHTS = {"part_number": 0.55, "description": 0.30, "unit_price": 0.15}
assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9

MATCH_THRESHOLD = 70.0


def add_spareparts_blocking_keys(records: pd.DataFrame) -> pd.DataFrame:
    df = records.copy()
    df["_mfr_code"] = df["mfr_part_number"].apply(extract_manufacturer_code)
    df["_part_digits"] = df["mfr_part_number"].apply(extract_part_digits)
    df["_desc_norm"] = df["description"].apply(normalize_description)
    df["_desc_first_word_soundex"] = df["_desc_norm"].apply(
        lambda d: soundex_safe(d.split()[0]) if d else ""
    )
    return df


def generate_spareparts_candidate_pairs(
    records_with_keys: pd.DataFrame,
    con: "duckdb.DuckDBPyConnection | None" = None,
) -> pd.DataFrame:
    owns_con = con is None
    if owns_con:
        con = duckdb.connect()
    con.register("sprecs", records_with_keys)

    query = """
    WITH pass_part_number AS (
        SELECT a.record_id AS record_id_a, b.record_id AS record_id_b
        FROM sprecs a JOIN sprecs b
          ON a._mfr_code = b._mfr_code AND a._mfr_code != ''
         AND a._part_digits = b._part_digits AND a._part_digits != ''
         AND a.record_id < b.record_id
    ),
    pass_description AS (
        SELECT a.record_id AS record_id_a, b.record_id AS record_id_b
        FROM sprecs a JOIN sprecs b
          ON a._mfr_code = b._mfr_code AND a._mfr_code != ''
         AND a._desc_first_word_soundex = b._desc_first_word_soundex
         AND a._desc_first_word_soundex != ''
         AND (a._part_digits = '' OR b._part_digits = '')
         AND a.record_id < b.record_id
    )
    SELECT record_id_a, record_id_b FROM pass_part_number
    UNION
    SELECT record_id_a, record_id_b FROM pass_description
    """
    pairs = con.execute(query).df()
    if owns_con:
        con.unregister("sprecs")
        con.close()
    return pairs


def _price_closeness(a: float | None, b: float | None, tolerance: float = 0.30) -> float | None:
    """Generous (30%) relative tolerance: unlike a facility's storage
    capacity, a material's unit price genuinely drifts over three years of
    purchase-order history (inflation, quantity-break pricing), so this is
    a soft corroborating signal, not a precise identity check."""
    if a is None or b is None:
        return None
    try:
        if a != a or b != b:  # NaN
            return None
    except TypeError:
        return None
    denom = max(abs(a), abs(b), 1.0)
    rel_err = abs(a - b) / denom
    return max(0.0, 100.0 * (1.0 - rel_err / tolerance))


def compute_spareparts_features(rec_a: dict, rec_b: dict) -> dict:
    mfr_a, mfr_b = extract_manufacturer_code(rec_a.get("mfr_part_number")), extract_manufacturer_code(rec_b.get("mfr_part_number"))
    part_number_score = part_number_match_score(rec_a.get("mfr_part_number"), rec_b.get("mfr_part_number"))
    description_score = fuzz.token_sort_ratio(
        normalize_description(rec_a.get("description")), normalize_description(rec_b.get("description"))
    )
    price_score = _price_closeness(rec_a.get("unit_price"), rec_b.get("unit_price"))
    return {
        "mfr_veto": bool(mfr_a and mfr_b and mfr_a != mfr_b),
        "part_number": part_number_score,
        "description": description_score,
        "unit_price": price_score,
    }


def score_pair(rec_a: dict, rec_b: dict) -> float:
    """Returns a 0..100 match score. Two extractable manufacturer codes
    that disagree is a hard veto (0), the spare-parts analog of the
    facility side's state-mismatch veto: a SEW part number and an SKF
    part number are never the same material regardless of how similar
    their descriptions read.

    Any sub-score that could not be computed (no part-number digits
    extractable on either side, or a missing unit price, which is the
    normal case for any pair that is not two purchase-order records) is
    excluded from the weighted average and its weight redistributed
    proportionally, the identical discipline erdq.similarity.score_pair
    and erdq.offender_matching.score_pair both use.
    """
    f = compute_spareparts_features(rec_a, rec_b)
    if f["mfr_veto"]:
        return 0.0
    parts = {"part_number": f["part_number"], "description": f["description"], "unit_price": f["unit_price"]}
    available = {k: v for k, v in parts.items() if v is not None}
    if not available:
        return 0.0
    weight_total = sum(WEIGHTS[k] for k in available)
    if weight_total == 0:
        return 0.0
    return sum(WEIGHTS[k] * v for k, v in available.items()) / weight_total


def is_match(rec_a: dict, rec_b: dict, threshold: float = MATCH_THRESHOLD) -> bool:
    return score_pair(rec_a, rec_b) >= threshold


def score_candidate_pairs(records_df: pd.DataFrame, candidate_pairs: pd.DataFrame) -> pd.DataFrame:
    records = records_df.set_index("record_id").to_dict("index")
    scores = [
        score_pair(records[a], records[b])
        for a, b in zip(candidate_pairs["record_id_a"], candidate_pairs["record_id_b"])
    ]
    out = candidate_pairs.copy()
    out["score"] = scores
    return out


def cluster_records(
    record_ids: list[str], scored_pairs: pd.DataFrame, threshold: float = MATCH_THRESHOLD
) -> dict[str, str]:
    uf = UnionFind(record_ids)
    matched = scored_pairs[scored_pairs["score"] >= threshold]
    for a, b in zip(matched["record_id_a"], matched["record_id_b"]):
        uf.union(a, b)
    return {rid: uf.find(rid) for rid in record_ids}
