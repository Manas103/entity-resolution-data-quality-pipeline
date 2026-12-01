"""Per-record facility contact and freshness data, generated independently
of entities.py / sources.py.

Every source system in this project keeps a human point of contact for
each facility record (a WMS operations contact, an ERP site manager, a
utility billing account holder, an insurance policyholder contact) and a
last-updated timestamp. Neither field exists in entities.py or sources.py
and neither is read by blocking.py, similarity.py, or matcher.py: this
module is downstream of entity resolution, not an input to it, so adding
it cannot change a single bit of the entity-resolution or schema-drift
numbers already measured and committed in this repository. It exists only
to give the publish-time governance layer (erdq/pii.py, erdq/publish.py,
erdq/gates.py) real personal data to classify, mask, and age-check.

Generation is deterministic, keyed off record_id (or an explicit row
index for scenario batches that do not carry a real record_id), with its
own independent RNG stream so it never perturbs the RNG sequence
entities.py / sources.py consume.
"""

from __future__ import annotations

import random
import zlib
from datetime import date, timedelta

import pandas as pd

FIRST_NAMES = [
    "James", "Maria", "Robert", "Linda", "David", "Patricia", "Michael",
    "Susan", "William", "Jessica", "Richard", "Karen", "Joseph", "Nancy",
    "Thomas", "Betty", "Charles", "Sandra", "Daniel", "Ashley", "Kevin",
    "Emily", "Brian", "Michelle", "George", "Amanda", "Edward", "Melissa",
]

LAST_NAMES = [
    "Nguyen", "Garcia", "Johnson", "Smith", "Patel", "Kim", "Rodriguez",
    "Brown", "Davis", "Martinez", "Wilson", "Anderson", "Taylor", "Moore",
    "Jackson", "Martin", "Lee", "Perez", "Thompson", "White", "Harris",
    "Clark", "Lewis", "Robinson", "Walker", "Young", "Allen", "King",
]

EMAIL_DOMAINS_BY_SOURCE = {
    "wms": "opslink-wms.com",
    "erp": "erp-vendor-hosted.com",
    "utility": "utilitybilling.example.com",
    "insurance": "policyholder-portal.example.com",
}

# how many days old a fresh record's timestamp is allowed to be, per
# source system: a WMS syncs daily, an insurance policyholder feed
# refreshes closer to monthly. Used only to pick a plausible fresh window;
# the freshness gate's SLA (erdq/gates.py) is a separate, explicit number.
FRESH_WINDOW_DAYS_BY_SOURCE = {
    "wms": 2,
    "erp": 5,
    "utility": 7,
    "insurance": 10,
}

# the fixed "as of" processing date every freshness measurement in this
# repo's governance layer is stated against. Fixed and in the past (not
# wall-clock "today"), so every number this module produces is exactly
# reproducible on any machine, on any date.
AS_OF = date(2026, 6, 15)


def _row_seed(base_seed: int, key: str) -> int:
    # a stable, deterministic per-row seed derived from a string key
    # (record_id or a scenario row key), independent of iteration order.
    # crc32, not the built-in hash(): str hashes are salted per process
    # (PYTHONHASHSEED), so hash() gave every process different contacts.
    # See DESIGN.md, "What building this found".
    return (base_seed * 1_000_003 + zlib.crc32(key.encode("utf-8"))) & 0xFFFFFFFF


def generate_contacts(records: pd.DataFrame, seed: int) -> pd.DataFrame:
    """One synthetic contact per record: name, email, phone.

    Keyed by (source_system, record_id) so the same record always gets the
    same contact regardless of what else is in the batch. All names,
    emails and phone numbers here are synthetic; no real person's data
    appears anywhere in this repository.
    """
    rows = []
    for record_id, source_system in zip(records["record_id"], records["source_system"]):
        rng = random.Random(_row_seed(seed, record_id))
        first = rng.choice(FIRST_NAMES)
        last = rng.choice(LAST_NAMES)
        domain = EMAIL_DOMAINS_BY_SOURCE[source_system]
        email = f"{first.lower()}.{last.lower()}@{domain}"
        phone = f"{rng.randint(200, 989)}-{rng.randint(200, 989)}-{rng.randint(1000, 9999)}"
        rows.append(
            {
                "record_id": record_id,
                "contact_name": f"{first} {last}",
                "contact_email": email,
                "contact_phone": phone,
            }
        )
    return pd.DataFrame(rows)


def attach_freshness(
    df: pd.DataFrame,
    source_system: str,
    seed: int,
    as_of: date = AS_OF,
    age_days_override: tuple[int, int] | None = None,
) -> pd.DataFrame:
    """Adds a source_updated_at column: each row's last-refresh date.

    By default every row gets a plausible fresh date for its source system
    (drawn uniformly from 0..FRESH_WINDOW_DAYS_BY_SOURCE[source_system]
    days before as_of). age_days_override=(lo, hi) replaces that window,
    which is how gate_scenarios.py builds a deliberately stale batch.
    """
    lo, hi = age_days_override if age_days_override is not None else (0, FRESH_WINDOW_DAYS_BY_SOURCE[source_system])
    out = df.copy()
    updated = []
    for i, record_id in enumerate(out.get("record_id", range(len(out)))):
        rng = random.Random(_row_seed(seed, f"{source_system}:{record_id}:{i}"))
        age = rng.randint(lo, hi)
        updated.append(as_of - timedelta(days=age))
    out["source_updated_at"] = updated
    return out
