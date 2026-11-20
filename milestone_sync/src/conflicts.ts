import type { ConflictRecord, MatchedGroup } from "./types.js";

export interface ReconciledGroup {
  canonicalId: string;
  title: string;
  agreedDueDate: string | null; // null when the group disagrees
  memberCount: number;
}

/**
 * The governing rule carried over from the base repo's held-field idea:
 * a matched group whose members disagree on the due date is never
 * silently resolved by picking one source or averaging. It is surfaced
 * as a conflict, with every source's date attached, for a human to decide.
 */
export function reconcileGroups(groups: MatchedGroup[]): {
  reconciled: ReconciledGroup[];
  conflicts: ConflictRecord[];
} {
  const reconciled: ReconciledGroup[] = [];
  const conflicts: ConflictRecord[] = [];

  for (const group of groups) {
    const dates = new Set(group.members.map((m) => m.dueDate));
    const title = group.members[0].title;
    if (dates.size === 1) {
      reconciled.push({
        canonicalId: group.canonicalId,
        title,
        agreedDueDate: group.members[0].dueDate,
        memberCount: group.members.length,
      });
    } else {
      reconciled.push({
        canonicalId: group.canonicalId,
        title,
        agreedDueDate: null,
        memberCount: group.members.length,
      });
      conflicts.push({
        canonicalId: group.canonicalId,
        title,
        disagreements: group.members.map((m) => ({
          source: m.source,
          sourceId: m.sourceId,
          dueDate: m.dueDate,
        })),
        status: "needs_review",
      });
    }
  }

  return { reconciled, conflicts };
}
