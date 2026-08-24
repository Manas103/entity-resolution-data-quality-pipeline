#!/usr/bin/env python
"""Runs the 31 seeded schema-drift scenarios plus a set of clean batches
through the quarantine layer and prints the quarantine / false-hold counts.

    python scripts/run_schema_drift_benchmark.py

31 scenarios span the three drift categories drift.py detects (11 renamed
columns, 10 changed types, 10 silent unit swaps); a batch is "caught" if
check_batch quarantines it. 20 untouched batches (5 per source system) are
run alongside to measure false holds: a clean batch that gets quarantined
by mistake. route_batches() is also exercised directly so the row-count
invariant (no batch's rows silently disappear between intake and the
store or the quarantine list) is checked on this same run, not just in
tests.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from erdq.drift import check_batch, route_batches
from erdq.drift_scenarios import build_clean_scenarios, build_drift_scenarios


def main() -> None:
    drift_scenarios = build_drift_scenarios()
    clean_scenarios = build_clean_scenarios()

    print(f"=== {len(drift_scenarios)} seeded drift scenarios ===")
    caught_by_category: dict[str, list[int]] = {}
    caught = 0
    for s in drift_scenarios:
        report = check_batch(s.df, s.source_system)
        caught_by_category.setdefault(s.category, [0, 0])
        caught_by_category[s.category][1] += 1
        status = "QUARANTINED" if report.quarantined else "MISSED"
        if report.quarantined:
            caught += 1
            caught_by_category[s.category][0] += 1
        print(f"  [{status:>11}] {s.name:55s} ({s.source_system}) -> {report.summary()}")

    print(f"\nquarantined {caught} of {len(drift_scenarios)} seeded drift scenarios")
    for category, (hit, total) in sorted(caught_by_category.items()):
        print(f"  {category}: {hit}/{total}")

    print(f"\n=== {len(clean_scenarios)} clean batches (false-hold check) ===")
    false_holds = 0
    for s in clean_scenarios:
        report = check_batch(s.df, s.source_system)
        status = "FALSE HOLD" if report.quarantined else "clean"
        if report.quarantined:
            false_holds += 1
        print(f"  [{status:>10}] {s.name:20s} ({s.source_system}) -> {report.summary()}")

    print(f"\n0 clean batches falsely held: {'PASS' if false_holds == 0 else 'FAIL'} "
          f"({false_holds} of {len(clean_scenarios)} clean batches held)")

    print("\n=== routing invariant check (route_batches) ===")
    named_batches = [(s.source_system, s.df) for s in drift_scenarios] + \
                     [(s.source_system, s.df) for s in clean_scenarios]
    result = route_batches(named_batches)
    print(f"total rows in:  {result['total_in']:,}")
    print(f"total rows out: {result['total_out']:,} "
          f"(stored: {len(result['stored']):,}, quarantined batches: {len(result['quarantined'])})")
    print(f"invariant total_in == total_out: {'PASS' if result['total_in'] == result['total_out'] else 'FAIL'}")

    print("\n=== summary ===")
    print(f"QUARANTINED {caught} OF {len(drift_scenarios)} SEEDED SCHEMA DRIFTS")
    print(f"FALSE HOLDS: {false_holds}")


if __name__ == "__main__":
    main()
