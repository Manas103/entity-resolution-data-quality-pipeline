import type { NormalizedMilestone, RawRecord } from "./types.js";

export function normalize(raw: RawRecord): NormalizedMilestone {
  if (raw.source === "tracker_a") {
    return {
      source: "tracker_a",
      sourceId: raw.record.issueKey,
      title: raw.record.summary,
      dueDate: raw.record.dueDate,
      container: raw.record.projectKey,
      updatedAtEpochMs: raw.record.updatedAtEpochMs,
    };
  }
  if (raw.source === "tracker_b") {
    return {
      source: "tracker_b",
      sourceId: raw.record.gid,
      title: raw.record.name,
      dueDate: raw.record.due_on,
      container: raw.record.workspace,
      updatedAtEpochMs: raw.record.modified_at_epoch_ms,
    };
  }
  return {
    source: "tracker_c",
    sourceId: String(raw.record.item_id),
    title: raw.record.title,
    dueDate: raw.record.date_column,
    container: raw.record.board_id,
    updatedAtEpochMs: raw.record.last_changed_ms,
  };
}
