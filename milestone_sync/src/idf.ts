import type { NormalizedMilestone } from "./types.js";

function tokenize(title: string): string[] {
  return title.toLowerCase().split(/\s+/).filter(Boolean);
}

/**
 * Corpus-wide inverse document frequency over title tokens. The generated
 * titles are built from a small template ("{quarter} {initiative} {kind}"),
 * so words like "internal", "town", "hall" or "q1" recur across dozens of
 * unrelated milestones while the initiative word ("vectorize", "birthday")
 * is comparatively rare. Weighting token overlap by idf is what lets the
 * matcher tell "same milestone, abbreviated" from "different milestone that
 * happens to share a quarter and an event type" apart; unweighted word or
 * character overlap cannot, since the generic words dominate the string.
 */
export function buildIdf(records: NormalizedMilestone[]): Map<string, number> {
  const df = new Map<string, number>();
  for (const r of records) {
    const seen = new Set(tokenize(r.title));
    for (const tok of seen) df.set(tok, (df.get(tok) ?? 0) + 1);
  }
  const n = records.length;
  const idf = new Map<string, number>();
  for (const [tok, count] of df) {
    idf.set(tok, Math.log((n + 1) / (count + 0.5)));
  }
  return idf;
}

export function tokensOf(title: string): string[] {
  return tokenize(title);
}
