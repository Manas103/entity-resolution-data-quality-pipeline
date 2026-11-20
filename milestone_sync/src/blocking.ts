import type { NormalizedMilestone } from "./types.js";

// Two-week buckets on the due date. A genuine date conflict in this dataset
// is at most 10 days wide, so comparing a record's own bucket plus its two
// neighbors still catches every true duplicate while cutting the candidate
// set from the full cross product.
function bucketOf(iso: string): number {
  const days = Date.parse(iso + "T00:00:00Z") / 86400000;
  return Math.floor(days / 14);
}

export interface Candidate {
  i: number;
  j: number;
}

export function buildCandidates(records: NormalizedMilestone[]): Candidate[] {
  const byBucket = new Map<number, number[]>();
  records.forEach((r, idx) => {
    const b = bucketOf(r.dueDate);
    for (const bb of [b - 1, b, b + 1]) {
      if (!byBucket.has(bb)) byBucket.set(bb, []);
      byBucket.get(bb)!.push(idx);
    }
  });

  const seen = new Set<string>();
  const candidates: Candidate[] = [];
  for (const indices of byBucket.values()) {
    for (let a = 0; a < indices.length; a++) {
      for (let b = a + 1; b < indices.length; b++) {
        const i = indices[a];
        const j = indices[b];
        if (records[i].source === records[j].source) continue; // duplicates are cross-tracker only
        const key = i < j ? `${i}:${j}` : `${j}:${i}`;
        if (seen.has(key)) continue;
        seen.add(key);
        candidates.push({ i: Math.min(i, j), j: Math.max(i, j) });
      }
    }
  }
  return candidates;
}
