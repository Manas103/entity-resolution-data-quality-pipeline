import type { NormalizedMilestone } from "./types.js";
import { evaluateMatch } from "./similarity.js";
import { buildIdf } from "./idf.js";
import type { MatchedPair } from "./matcher.js";

// Deliberately the slow, obviously-correct path: every cross-tracker pair,
// no blocking. Diffed exactly against the blocked matcher in tests so a
// blocking bug (a true duplicate falling outside every bucket window) would
// be caught rather than silently losing a match.
export function bruteForcePairs(records: NormalizedMilestone[]): MatchedPair[] {
  const idf = buildIdf(records);
  const matched: MatchedPair[] = [];
  for (let i = 0; i < records.length; i++) {
    for (let j = i + 1; j < records.length; j++) {
      if (records[i].source === records[j].source) continue;
      const decision = evaluateMatch(records[i].title, records[j].title, records[i].dueDate, records[j].dueDate, idf);
      if (decision.isMatch) matched.push({ i, j, score: decision.titleSimilarity });
    }
  }
  return matched;
}

export function pairSetKey(pairs: MatchedPair[]): Set<string> {
  return new Set(pairs.map((p) => `${p.i}:${p.j}`));
}
