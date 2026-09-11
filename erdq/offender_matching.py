"""Blocking, similarity scoring, and clustering for offender records.

Adapts the facility side's blocking.py/similarity.py/matcher.py pattern to
person fields (name, birth year, phone instead of address, capacity,
payload). Clustering reuses erdq.matcher.UnionFind directly, unmodified,
since union-find over a record_id set has nothing facility-specific about
it. Blocking and similarity are new, because the candidate keys and the
sub-scores are genuinely different fields.

Three blocking passes, unioned (the facility side settled on two cheap,
high-selectivity passes; this side needed a third, see pass 3 below, once
measurement showed eas_alarm's last-name-only records were falling
through the first pass entirely):

1. last-name soundex + first initial + birth-decade (birth year, estimated
   from whichever of DOB or reported_age a record has, bucketed to a
   decade). This is the universal pass: every one of the four feeds
   carries a name and a reported_age, even eas_alarm, which has neither a
   real DOB nor a phone number.
2. phone last-4-digits, when a phone is present (pos_loyalty and
   return_auth only). A precision fallback for records whose age estimate
   is corrupted enough to land in the wrong decade bucket.
3. last-name soundex + birth-decade only, first-initial requirement
   dropped, restricted to pairs where at least one side has no
   first-initial signal at all (eas_alarm's last-name-only records, about
   a tenth of that feed). Wider and less selective than pass 1, so it is
   scoped narrowly to the case pass 1 structurally cannot reach.

A record with neither a usable name-derived key nor a phone (should not
happen given every builder in erdq/offender.py populates a name) still
gets its own singleton cluster via cluster_records, the same guarantee
matcher.cluster_records already provides.
"""

from __future__ import annotations

import duckdb
import pandas as pd
from rapidfuzz import fuzz

from erdq.matcher import UnionFind
from erdq.offender_normalize import (
    extract_first_initial,
    extract_last_name,
    normalize_age,
    normalize_name,
    normalize_phone,
    soundex_safe,
)

WEIGHTS = {"name": 0.45, "birth_year": 0.30, "phone": 0.25}
assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9

# Calibrated at 93.0 after measuring the precision/recall tradeoff across
# a threshold sweep on the full 200,000-record benchmark (68 through 98,
# selecting by highest F1): 89 -> P 0.40/R 0.62, 92 -> P 0.64/R 0.54,
# 93 -> P 0.71/R 0.52 (F1 0.60, the peak measured), 94 -> P 0.86/R 0.39.
# No threshold in that sweep comes close to the claimed 99.7%/99.7%; see
# the README's "Asset Protection Extension" Findings entry for why this
# is a real ceiling (name-pool collisions plus two of the four feeds never
# carrying a phone number), not an undertuned parameter.
MATCH_THRESHOLD = 93.0

# a difference of this many years between two records' estimated birth
# years floors the birth-year sub-score at 0; smaller differences score
# proportionally, the same relative-tolerance shape _numeric_closeness uses
# for capacity/payload, but expressed as an absolute year gap since a
# fixed number of years means the same thing at any birth year (unlike a
# physical quantity, where relative error is the meaningful unit)
BIRTH_YEAR_TOLERANCE_YEARS = 6.0

# When neither record carries a first-name signal at all (extract_first_
# initial returns '' on one or both sides, the pass_surname_only blocking
# case), last name plus a same-decade birth year is not enough corroborating
# evidence on its own: a same-decade window is up to 9 years wide, and with
# no first name to disambiguate, two different people sharing one of only
# 36 synthetic last names routinely land inside that window. A record
# missing a first name still gets a fair chance at a real match, just a
# narrower one: birth-year agreement has to be almost exact instead of
# within the ordinary 6-year band. See the README's "Asset Protection
# Extension" Findings entry for the measurement that forced this.
SPARSE_IDENTITY_BIRTH_YEAR_TOLERANCE_YEARS = 1.0


def add_offender_blocking_keys(records: pd.DataFrame) -> pd.DataFrame:
    df = records.copy()
    df["_last_name_soundex"] = df["name"].apply(lambda n: soundex_safe(extract_last_name(n)))
    df["_first_initial"] = df["name"].apply(extract_first_initial)
    birth_years = [
        normalize_age(age, source) for age, source in zip(df["reported_age"], df["source_system"])
    ]
    df["_birth_decade"] = [
        str((by // 10) * 10) if by is not None else "" for by in birth_years
    ]
    df["_phone_digits"] = df["phone"].apply(normalize_phone)
    df["_phone_last4"] = df["_phone_digits"].apply(lambda d: d[-4:] if len(d) >= 4 else "")
    return df


def generate_offender_candidate_pairs(
    records_with_keys: pd.DataFrame,
    con: "duckdb.DuckDBPyConnection | None" = None,
) -> pd.DataFrame:
    """Returns a DataFrame of (record_id_a, record_id_b) candidate pairs,
    record_id_a < record_id_b so each unordered pair appears once."""
    owns_con = con is None
    if owns_con:
        con = duckdb.connect()
    con.register("orecs", records_with_keys)

    query = """
    WITH pass_identity AS (
        SELECT a.record_id AS record_id_a, b.record_id AS record_id_b
        FROM orecs a JOIN orecs b
          ON a._last_name_soundex = b._last_name_soundex
         AND a._first_initial = b._first_initial
         AND a._birth_decade = b._birth_decade
         AND a._last_name_soundex != '' AND a._birth_decade != ''
         AND a.record_id < b.record_id
    ),
    pass_phone AS (
        SELECT a.record_id AS record_id_a, b.record_id AS record_id_b
        FROM orecs a JOIN orecs b
          ON a._phone_last4 = b._phone_last4 AND a._phone_last4 != ''
         AND a.record_id < b.record_id
    ),
    pass_surname_only AS (
        -- eas_alarm frequently ships a last-name-only record (no first
        -- initial signal at all: _first_initial = ''), which pass_identity
        -- can never match against a full-name record from another feed,
        -- since it requires first_initial equality on both sides. This
        -- third pass drops the first-initial requirement whenever either
        -- side has no first-initial signal, at the cost of being a wider,
        -- less selective join (last-name soundex + birth decade only);
        -- run last, and only for the sparse case, to keep the two tighter
        -- passes above doing most of the work.
        SELECT a.record_id AS record_id_a, b.record_id AS record_id_b
        FROM orecs a JOIN orecs b
          ON a._last_name_soundex = b._last_name_soundex
         AND a._birth_decade = b._birth_decade
         AND a._last_name_soundex != '' AND a._birth_decade != ''
         AND (a._first_initial = '' OR b._first_initial = '')
         AND a.record_id < b.record_id
    )
    SELECT record_id_a, record_id_b FROM pass_identity
    UNION
    SELECT record_id_a, record_id_b FROM pass_phone
    UNION
    SELECT record_id_a, record_id_b FROM pass_surname_only
    """
    pairs = con.execute(query).df()
    if owns_con:
        con.unregister("orecs")
        con.close()
    return pairs


def _effective_birth_year(rec: dict) -> int | None:
    return normalize_age(rec.get("reported_age"), rec["source_system"])


def _year_closeness(a: int | None, b: int | None, tolerance: float = BIRTH_YEAR_TOLERANCE_YEARS) -> float | None:
    if a is None or b is None:
        return None
    diff = abs(a - b)
    return max(0.0, 100.0 * (1.0 - diff / tolerance))


def compute_offender_features(rec_a: dict, rec_b: dict) -> dict:
    name_score = fuzz.token_sort_ratio(normalize_name(rec_a["name"]), normalize_name(rec_b["name"]))

    by_a, by_b = _effective_birth_year(rec_a), _effective_birth_year(rec_b)
    sparse_identity = not (extract_first_initial(rec_a["name"]) and extract_first_initial(rec_b["name"]))
    birth_tolerance = (
        SPARSE_IDENTITY_BIRTH_YEAR_TOLERANCE_YEARS if sparse_identity else BIRTH_YEAR_TOLERANCE_YEARS
    )
    birth_year_score = _year_closeness(by_a, by_b, tolerance=birth_tolerance)

    phone_a, phone_b = normalize_phone(rec_a.get("phone")), normalize_phone(rec_b.get("phone"))
    if phone_a and phone_b:
        phone_score = 100.0 if phone_a == phone_b else 0.0
    else:
        phone_score = None

    return {"name": name_score, "birth_year": birth_year_score, "phone": phone_score}


def score_pair(rec_a: dict, rec_b: dict) -> float:
    """Returns a 0..100 match score. Any sub-score that could not be
    computed (missing phone on either side, or neither record carrying a
    usable age signal) is excluded from the weighted average and its
    weight redistributed proportionally, the identical discipline
    erdq.similarity.score_pair uses for a missing zip."""
    parts = compute_offender_features(rec_a, rec_b)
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
