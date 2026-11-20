export type SourceSystem = "tracker_a" | "tracker_b" | "tracker_c";

// Every tracker owns its own id scheme and schema on purpose: the point of
// this extension is reconciling systems that were never designed to agree.
export interface TrackerARecord {
  issueKey: string; // e.g. "REL-1042"
  summary: string;
  dueDate: string; // ISO date
  projectKey: string;
  updatedAtEpochMs: number;
}

export interface TrackerBRecord {
  gid: string; // numeric-looking string id, Asana-style
  name: string;
  due_on: string; // ISO date
  workspace: string;
  modified_at_epoch_ms: number;
}

export interface TrackerCRecord {
  item_id: number;
  title: string;
  date_column: string; // ISO date
  board_id: string;
  last_changed_ms: number;
}

export type RawRecord =
  | { source: "tracker_a"; record: TrackerARecord }
  | { source: "tracker_b"; record: TrackerBRecord }
  | { source: "tracker_c"; record: TrackerCRecord };

// Common shape every tracker's record is normalized into before matching.
export interface NormalizedMilestone {
  source: SourceSystem;
  sourceId: string;
  title: string;
  dueDate: string;
  container: string; // projectKey / workspace / board_id, whatever that source calls it
  updatedAtEpochMs: number;
}

export interface GroundTruthMilestone {
  truthId: string;
  canonicalTitle: string;
  canonicalDueDate: string;
  // which sources carry this milestone, and what each one independently
  // believes the title/date are (title variation and, for some, a disagreeing date)
  presentIn: SourceSystem[];
  hasDateConflict: boolean;
}

export interface MatchedGroup {
  canonicalId: string;
  members: NormalizedMilestone[];
}

export interface ConflictRecord {
  canonicalId: string;
  title: string;
  disagreements: { source: SourceSystem; sourceId: string; dueDate: string }[];
  status: "needs_review";
}

export interface SyncResult {
  canonicalId: string;
  rowChanged: boolean;
  conflict: boolean;
}
