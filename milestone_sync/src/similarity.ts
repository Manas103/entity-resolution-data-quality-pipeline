import { tokensOf } from "./idf.js";

export function daysBetween(isoA: string, isoB: string): number {
  const a = Date.parse(isoA + "T00:00:00Z");
  const b = Date.parse(isoB + "T00:00:00Z");
  return Math.abs(a - b) / 86400000;
}

/**
 * IDF-weighted Dice coefficient over title tokens (see idf.ts for why
 * unweighted overlap is not discriminating enough on this title template).
 */
export function weightedTitleSimilarity(a: string, b: string, idf: Map<string, number>): number {
  if (a === b) return 1;
  const ta = tokensOf(a);
  const tb = tokensOf(b);
  const weight = (tok: string) => idf.get(tok) ?? 1;

  const setB = new Set(tb);
  let shared = 0;
  for (const tok of ta) if (setB.has(tok)) shared += weight(tok);
  const totalA = ta.reduce((s, t) => s + weight(t), 0);
  const totalB = tb.reduce((s, t) => s + weight(t), 0);
  if (totalA + totalB === 0) return 0;
  return (2 * shared) / (totalA + totalB);
}

export const TITLE_MATCH_THRESHOLD = 0.75;
// A real tracked milestone drifting apart across systems is title-only
// variation (abbreviation, reordering); a genuine date *disagreement* about
// the same milestone, seeded into this dataset, runs at most 9 days wide.
// Beyond that it is a different milestone that happens to share wording
// (the title template has only 4 x 12 x 12 combinations, so exact
// collisions do happen), so date proximity is a hard gate, not a bonus.
export const MAX_MATCH_DATE_GAP_DAYS = 10;

export interface MatchDecision {
  titleSimilarity: number;
  dateGapDays: number;
  isMatch: boolean;
}

export function evaluateMatch(
  titleA: string,
  titleB: string,
  dateA: string,
  dateB: string,
  idf: Map<string, number>
): MatchDecision {
  const titleSimilarity = weightedTitleSimilarity(titleA, titleB, idf);
  const dateGapDays = daysBetween(dateA, dateB);
  return {
    titleSimilarity,
    dateGapDays,
    isMatch: titleSimilarity >= TITLE_MATCH_THRESHOLD && dateGapDays <= MAX_MATCH_DATE_GAP_DAYS,
  };
}
