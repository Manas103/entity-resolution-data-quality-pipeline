import type { MatchedGroup, NormalizedMilestone } from "./types.js";
import { buildCandidates } from "./blocking.js";
import { evaluateMatch } from "./similarity.js";
import { buildIdf } from "./idf.js";

export interface MatchedPair {
  i: number;
  j: number;
  score: number;
}

export function findMatchedPairs(records: NormalizedMilestone[]): MatchedPair[] {
  const idf = buildIdf(records);
  const candidates = buildCandidates(records);
  const matched: MatchedPair[] = [];
  for (const { i, j } of candidates) {
    const decision = evaluateMatch(records[i].title, records[j].title, records[i].dueDate, records[j].dueDate, idf);
    if (decision.isMatch) matched.push({ i, j, score: decision.titleSimilarity });
  }
  return matched;
}

class UnionFind {
  parent: number[];
  constructor(n: number) {
    this.parent = Array.from({ length: n }, (_, i) => i);
  }
  find(x: number): number {
    while (this.parent[x] !== x) {
      this.parent[x] = this.parent[this.parent[x]];
      x = this.parent[x];
    }
    return x;
  }
  union(a: number, b: number) {
    const ra = this.find(a);
    const rb = this.find(b);
    if (ra !== rb) this.parent[ra] = rb;
  }
}

export function groupMatches(records: NormalizedMilestone[], pairs: MatchedPair[]): MatchedGroup[] {
  const uf = new UnionFind(records.length);
  for (const { i, j } of pairs) uf.union(i, j);

  const groups = new Map<number, number[]>();
  records.forEach((_, idx) => {
    const root = uf.find(idx);
    if (!groups.has(root)) groups.set(root, []);
    groups.get(root)!.push(idx);
  });

  const result: MatchedGroup[] = [];
  let n = 0;
  for (const indices of groups.values()) {
    const members = indices.map((i) => records[i]);
    // deterministic canonical id, not dependent on insertion order
    const canonicalId = `canon-${n++}`;
    result.push({ canonicalId, members });
  }
  return result;
}
