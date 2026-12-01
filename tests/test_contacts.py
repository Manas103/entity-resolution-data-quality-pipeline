import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from erdq.contacts import attach_freshness, generate_contacts


def test_generate_contacts_is_deterministic_by_record_id():
    records = pd.DataFrame(
        {"record_id": ["REC-0000001", "REC-0000002"], "source_system": ["wms", "erp"]}
    )
    a = generate_contacts(records, seed=1)
    b = generate_contacts(records, seed=1)
    assert a["contact_name"].tolist() == b["contact_name"].tolist()
    assert a["contact_email"].tolist() == b["contact_email"].tolist()


def test_generate_contacts_is_identical_across_processes():
    """Regression: the per-row seed used the built-in hash(), which is salted
    per process, so two processes (two Airflow tasks, two benchmark runs)
    generated different contacts for the same record."""
    code = "\n".join([
        "import pandas as pd",
        "from erdq.contacts import generate_contacts, attach_freshness",
        "r = pd.DataFrame({'record_id': ['REC-0000001', 'REC-0000002'], 'source_system': ['wms', 'erp']})",
        "c = generate_contacts(r, seed=7)",
        "f = attach_freshness(r, 'insurance', seed=7)",
        "print(c['contact_email'].tolist(), [d.isoformat() for d in f['source_updated_at']])",
    ])
    repo = Path(__file__).resolve().parent.parent
    outs = set()
    for hash_seed in ("1", "2", "random"):
        env = dict(os.environ, PYTHONHASHSEED=hash_seed, PYTHONPATH=str(repo))
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
        outs.add(out.stdout)
    assert len(outs) == 1


def test_generate_contacts_gives_every_record_a_contact():
    records = pd.DataFrame(
        {"record_id": [f"REC-{i:07d}" for i in range(50)], "source_system": ["wms"] * 50}
    )
    contacts = generate_contacts(records, seed=1)
    assert len(contacts) == 50
    assert contacts["contact_name"].notna().all()
    assert contacts["contact_email"].str.contains("@").all()


def test_attach_freshness_default_window_is_within_sla():
    records = pd.DataFrame({"record_id": [f"REC-{i:07d}" for i in range(20)]})
    out = attach_freshness(records, "wms", seed=1, as_of=date(2026, 6, 15))
    ages = out["source_updated_at"].apply(lambda d: (date(2026, 6, 15) - d).days)
    assert (ages >= 0).all()
    assert (ages <= 2).all()  # FRESH_WINDOW_DAYS_BY_SOURCE["wms"]


def test_attach_freshness_override_produces_stale_dates():
    records = pd.DataFrame({"record_id": [f"REC-{i:07d}" for i in range(20)]})
    out = attach_freshness(
        records, "wms", seed=1, as_of=date(2026, 6, 15), age_days_override=(30, 90)
    )
    ages = out["source_updated_at"].apply(lambda d: (date(2026, 6, 15) - d).days)
    assert (ages >= 30).all()
    assert (ages <= 90).all()
