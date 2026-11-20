import { describe, expect, it } from "vitest";
import { generateDataset } from "../src/generate.js";
import { normalize } from "../src/normalize.js";
import { findMatchedPairs, groupMatches } from "../src/matcher.js";
import { bruteForcePairs, pairSetKey } from "../src/oracle.js";
import { reconcileGroups } from "../src/conflicts.js";

describe("dataset generation", () => {
  it("produces exactly 260 raw records from 3 trackers", () => {
    const { rawRecords } = generateDataset();
    expect(rawRecords.length).toBe(260);
    const bySource = { tracker_a: 0, tracker_b: 0, tracker_c: 0 };
    for (const r of rawRecords) bySource[r.source]++;
    expect(bySource.tracker_a + bySource.tracker_b + bySource.tracker_c).toBe(260);
    expect(bySource.tracker_a).toBeGreaterThan(0);
    expect(bySource.tracker_b).toBeGreaterThan(0);
    expect(bySource.tracker_c).toBeGreaterThan(0);
  });

  it("is deterministic for a fixed seed", () => {
    const a = generateDataset(42);
    const b = generateDataset(42);
    expect(a.rawRecords).toEqual(b.rawRecords);
  });
});

describe("blocked matcher vs brute-force oracle", () => {
  it("finds exactly the same candidate pair set as the unblocked oracle", () => {
    const { rawRecords } = generateDataset();
    const normalized = rawRecords.map(normalize);
    const blocked = findMatchedPairs(normalized);
    const brute = bruteForcePairs(normalized);
    expect(pairSetKey(blocked)).toEqual(pairSetKey(brute));
  });

  it("never matches two records from the same tracker", () => {
    const { rawRecords } = generateDataset();
    const normalized = rawRecords.map(normalize);
    const pairs = findMatchedPairs(normalized);
    for (const { i, j } of pairs) {
      expect(normalized[i].source).not.toBe(normalized[j].source);
    }
  });
});

describe("conflict reconciliation", () => {
  it("never silently picks a date when sources disagree", () => {
    const { rawRecords } = generateDataset();
    const normalized = rawRecords.map(normalize);
    const pairs = findMatchedPairs(normalized);
    const groups = groupMatches(normalized, pairs);
    const { reconciled, conflicts } = reconcileGroups(groups);

    for (const conflict of conflicts) {
      const row = reconciled.find((r) => r.canonicalId === conflict.canonicalId)!;
      expect(row.agreedDueDate).toBeNull();
      const distinctDates = new Set(conflict.disagreements.map((d) => d.dueDate));
      expect(distinctDates.size).toBeGreaterThan(1);
    }
  });

  it("agrees on a single date for every non-conflicted group", () => {
    const { rawRecords } = generateDataset();
    const normalized = rawRecords.map(normalize);
    const pairs = findMatchedPairs(normalized);
    const groups = groupMatches(normalized, pairs);
    const { reconciled, conflicts } = reconcileGroups(groups);
    const conflictedIds = new Set(conflicts.map((c) => c.canonicalId));

    for (const row of reconciled) {
      if (!conflictedIds.has(row.canonicalId)) {
        expect(row.agreedDueDate).not.toBeNull();
      }
    }
  });
});
