import type { NormalizedMilestone } from "./types.js";

interface StoredRow {
  title: string;
  dueDate: string;
  container: string;
  updatedAtEpochMs: number;
}

/**
 * The canonical per-tracker-record store. Keyed by (source, sourceId), the
 * one stable identity each tracker actually guarantees. Idempotency is
 * content-based: re-applying a record whose title/date/container/updatedAt
 * are byte-identical to what is already stored is a no-op, which is what
 * makes a full re-sync change 0 rows instead of rewriting everything.
 *
 * PostgreSQL is the documented production target (see sql/milestone_schema.sql);
 * this in-memory Map is the exercised path for tests and the benchmark,
 * following the same documented-not-exercised-live precedent as the base
 * repo's PostgreSQL publish target.
 */
export class MilestoneStore {
  private rows = new Map<string, StoredRow>();

  key(source: string, sourceId: string): string {
    return `${source}:${sourceId}`;
  }

  // Returns whether applying this record actually changed stored state.
  apply(rec: NormalizedMilestone): boolean {
    const k = this.key(rec.source, rec.sourceId);
    const existing = this.rows.get(k);
    const next: StoredRow = {
      title: rec.title,
      dueDate: rec.dueDate,
      container: rec.container,
      updatedAtEpochMs: rec.updatedAtEpochMs,
    };
    if (
      existing &&
      existing.title === next.title &&
      existing.dueDate === next.dueDate &&
      existing.container === next.container &&
      existing.updatedAtEpochMs === next.updatedAtEpochMs
    ) {
      return false;
    }
    this.rows.set(k, next);
    return true;
  }

  size(): number {
    return this.rows.size;
  }

  snapshot(): NormalizedMilestone[] {
    const out: NormalizedMilestone[] = [];
    for (const [k, v] of this.rows) {
      const [source, sourceId] = k.split(":") as [NormalizedMilestone["source"], string];
      out.push({ source, sourceId, title: v.title, dueDate: v.dueDate, container: v.container, updatedAtEpochMs: v.updatedAtEpochMs });
    }
    return out;
  }
}
