"""DuckDB-backed blocking: turns 200,000 records into a bounded candidate set.

A naive comparison of every record against every other is C(200000, 2),
about 2*10^10 pairs, and is not attempted. Two independent blocking
passes are computed in pandas and unioned with a DuckDB self-join:

1. state + zip3 (first three digits of the 5-digit zip). Zip is stable
   across every source except the 5% of utility records that ship it
   blank.
2. state + exact street number. The house number is never unit-converted
   or spelling-corrupted by any source generator, and survives the
   insurance source's occasional adjacent-character transposition typo
   the overwhelming majority of the time (an 8%-probability single swap
   landing inside the leading number token is rare given the token is
   usually 3-4 digits inside a longer address string).

A third pass on soundex(street_name) was tried and dropped: the street
name vocabulary is only 20 words, so state + soundex(street_name) blocks
average roughly 500 records each and turn into tens of millions of
candidate pairs for almost no recall gain over the two passes above,
which is exactly the low-selectivity failure mode blocking exists to
avoid.
"""

from __future__ import annotations

import duckdb
import pandas as pd

from erdq.normalize import parse_address


def add_blocking_keys(records: pd.DataFrame) -> pd.DataFrame:
    df = records.copy()
    parsed = df["street_address"].apply(parse_address)
    df["_street_number"] = parsed.apply(lambda t: t[0])
    df["_street_name"] = parsed.apply(lambda t: t[1])
    df["_street_type"] = parsed.apply(lambda t: t[2])
    df["_zip3"] = df["zip5"].fillna("").astype(str).str.slice(0, 3)
    return df


def generate_candidate_pairs(
    records_with_keys: pd.DataFrame,
    con: "duckdb.DuckDBPyConnection | None" = None,
) -> pd.DataFrame:
    """Returns a DataFrame of (record_id_a, record_id_b) candidate pairs.

    record_id_a < record_id_b (string order) so each unordered pair
    appears once.
    """
    owns_con = con is None
    if owns_con:
        con = duckdb.connect()
    con.register("recs", records_with_keys)

    query = """
    WITH pass_zip AS (
        SELECT a.record_id AS record_id_a, b.record_id AS record_id_b
        FROM recs a JOIN recs b
          ON a.state = b.state AND a._zip3 = b._zip3 AND a._zip3 != ''
         AND a.record_id < b.record_id
    ),
    pass_street_number AS (
        SELECT a.record_id AS record_id_a, b.record_id AS record_id_b
        FROM recs a JOIN recs b
          ON a.state = b.state
         AND a._street_number = b._street_number AND a._street_number != ''
         AND a.record_id < b.record_id
    )
    SELECT record_id_a, record_id_b FROM pass_zip
    UNION
    SELECT record_id_a, record_id_b FROM pass_street_number
    """
    pairs = con.execute(query).df()
    if owns_con:
        con.unregister("recs")
        con.close()
    return pairs
