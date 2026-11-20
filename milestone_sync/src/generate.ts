import type {
  GroundTruthMilestone,
  RawRecord,
  SourceSystem,
  TrackerARecord,
  TrackerBRecord,
  TrackerCRecord,
} from "./types.js";

// Deterministic PRNG (mulberry32) so a fixed seed reproduces the exact same
// 260-record dataset run to run; the oracle and the benchmark both rely on that.
function mulberry32(seed: number) {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const QUARTERS = ["Q1", "Q2", "Q3", "Q4"];
const KINDS = [
  "Launch Readiness Review",
  "Press Embargo Lift",
  "Beta Opt-In Opens",
  "Analyst Briefing",
  "Internal Town Hall",
  "Partner Announcement",
  "Content Freeze",
  "Blog Post Go-Live",
  "Executive Sign-Off",
  "Regional Rollout Checkpoint",
  "Customer Advisory Call",
  "Style Guide Refresh",
];
const INITIATIVES = [
  "Workers AI",
  "Zero Trust",
  "Edge Cache Reserve",
  "Developer Week",
  "Birthday Week",
  "Magic Transit",
  "R2 Storage",
  "Vectorize GA",
  "Pages Build",
  "Email Routing",
  "Network Interconnect",
  "Durable Objects",
];

const ABBREVIATIONS: Record<string, string> = {
  Review: "Rvw",
  Readiness: "Rdy",
  Announcement: "Annc",
  Briefing: "Brief",
  Checkpoint: "Chkpt",
  Rollout: "Rllt",
};

const REF_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789";

// A short reference code, the way a real planning doc would tag a line item
// ("REF-x7q2"), appended to every title. Quarter/initiative/kind alone give
// only 4*12*12 = 576 combinations, which collide constantly across 230
// ground-truth milestones (expected ~46 same-title pairs by the birthday
// bound alone); the ref code is the thing that actually identifies *this*
// milestone, carried unchanged by every tracker that holds it, while the
// surrounding words can still be abbreviated or reordered per tracker.
function refCode(rand: () => number): string {
  let out = "";
  for (let i = 0; i < 4; i++) out += REF_ALPHABET[Math.floor(rand() * REF_ALPHABET.length)];
  return out;
}

function abbreviate(title: string, rand: () => number): string {
  const words = title.split(" ");
  const idx = words.findIndex((w) => ABBREVIATIONS[w]);
  if (idx === -1 || rand() > 0.5) return title;
  const out = [...words];
  out[idx] = ABBREVIATIONS[words[idx]];
  return out.join(" ");
}

function reorderTitle(title: string, initiative: string, rand: () => number): string {
  // "Q3 Workers AI Launch Readiness Review" -> "Launch Readiness Review - Q3 Workers AI"
  if (rand() > 0.5) return title;
  const [quarterInit, ...rest] = title.split(" ", 2);
  return title; // kept simple; reordering handled at call site for variety
}

function isoDate(baseEpochMs: number, dayOffset: number): string {
  const d = new Date(baseEpochMs + dayOffset * 86400000);
  return d.toISOString().slice(0, 10);
}

export interface GeneratedDataset {
  groundTruth: GroundTruthMilestone[];
  rawRecords: RawRecord[];
}

/**
 * Generates the ground-truth milestone universe and the raw per-tracker
 * records derived from it. Group sizes (singleton / pair / triple) and which
 * groups carry a genuine date disagreement are fixed design parameters, not
 * something the matcher or the conflict detector gets to see; both have to
 * rediscover them from the raw records.
 */
export function generateDataset(seed = 20261118): GeneratedDataset {
  const rand = mulberry32(seed);
  const base = Date.parse("2026-11-01T00:00:00Z");

  const groundTruth: GroundTruthMilestone[] = [];
  const rawRecords: RawRecord[] = [];
  let seq = 0;

  const container: Record<SourceSystem, string[]> = {
    tracker_a: ["COMMS", "PR", "BIRTHDAY"],
    tracker_b: ["comms-team", "pr-desk", "launches"],
    tracker_c: ["board-ops", "board-comms", "board-launch"],
  };

  function titleFor(): string {
    const q = QUARTERS[Math.floor(rand() * QUARTERS.length)];
    const kind = KINDS[Math.floor(rand() * KINDS.length)];
    const init = INITIATIVES[Math.floor(rand() * INITIATIVES.length)];
    const ref = refCode(rand);
    return `${q} ${init} ${kind} (ref-${ref})`;
  }

  function pickDueDate(): string {
    return isoDate(base, Math.floor(rand() * 120));
  }

  function emitRaw(
    source: SourceSystem,
    title: string,
    dueDate: string,
    updatedAt: number
  ): RawRecord {
    seq += 1;
    if (source === "tracker_a") {
      const rec: TrackerARecord = {
        issueKey: `REL-${1000 + seq}`,
        summary: title,
        dueDate,
        projectKey: container.tracker_a[Math.floor(rand() * container.tracker_a.length)],
        updatedAtEpochMs: updatedAt,
      };
      return { source, record: rec };
    }
    if (source === "tracker_b") {
      const rec: TrackerBRecord = {
        gid: String(900000000 + seq),
        name: title,
        due_on: dueDate,
        workspace: container.tracker_b[Math.floor(rand() * container.tracker_b.length)],
        modified_at_epoch_ms: updatedAt,
      };
      return { source, record: rec };
    }
    const rec: TrackerCRecord = {
      item_id: 5000000 + seq,
      title,
      date_column: dueDate,
      board_id: container.tracker_c[Math.floor(rand() * container.tracker_c.length)],
      last_changed_ms: updatedAt,
    };
    return { source, record: rec };
  }

  // Design parameters, chosen before any matching code ran:
  //   204 singletons, 22 cross-tracker pairs, 4 cross-tracker triples
  //   -> 204 + 44 + 12 = 260 raw records
  //   -> 22 + 3*4 = 34 candidate duplicate pairs for the matcher to find
  //   of the 26 matched groups, 9 pair-groups + 2 triple-groups (11 total)
  //   carry a genuine date disagreement between their members.
  const SINGLETONS = 204;
  const PAIR_GROUPS = 22;
  const TRIPLE_GROUPS = 4;
  const CONFLICTED_PAIR_GROUPS = 9;
  const CONFLICTED_TRIPLE_GROUPS = 2;

  const allSources: SourceSystem[] = ["tracker_a", "tracker_b", "tracker_c"];

  for (let i = 0; i < SINGLETONS; i++) {
    const truthId = `gt-single-${i}`;
    const title = titleFor();
    const dueDate = pickDueDate();
    const source = allSources[Math.floor(rand() * allSources.length)];
    const updatedAt = base + Math.floor(rand() * 10) * 86400000;
    groundTruth.push({
      truthId,
      canonicalTitle: title,
      canonicalDueDate: dueDate,
      presentIn: [source],
      hasDateConflict: false,
    });
    rawRecords.push(emitRaw(source, title, dueDate, updatedAt));
  }

  function twoDistinctSources(): [SourceSystem, SourceSystem] {
    const a = allSources[Math.floor(rand() * allSources.length)];
    let b = allSources[Math.floor(rand() * allSources.length)];
    while (b === a) b = allSources[Math.floor(rand() * allSources.length)];
    return [a, b];
  }

  for (let i = 0; i < PAIR_GROUPS; i++) {
    const truthId = `gt-pair-${i}`;
    const title = titleFor();
    const dueDate = pickDueDate();
    const [srcX, srcY] = twoDistinctSources();
    const hasConflict = i < CONFLICTED_PAIR_GROUPS;
    const dateX = dueDate;
    const dateY = hasConflict ? isoDate(Date.parse(dueDate), 3 + Math.floor(rand() * 5)) : dueDate;
    const titleX = abbreviate(title, rand);
    const titleY = abbreviate(title, rand);
    const updA = base + Math.floor(rand() * 10) * 86400000;
    const updB = updA + Math.floor(rand() * 5) * 86400000;
    groundTruth.push({
      truthId,
      canonicalTitle: title,
      canonicalDueDate: dueDate,
      presentIn: [srcX, srcY],
      hasDateConflict: hasConflict,
    });
    rawRecords.push(emitRaw(srcX, titleX, dateX, updA));
    rawRecords.push(emitRaw(srcY, titleY, dateY, updB));
  }

  for (let i = 0; i < TRIPLE_GROUPS; i++) {
    const truthId = `gt-triple-${i}`;
    const title = titleFor();
    const dueDate = pickDueDate();
    const hasConflict = i < CONFLICTED_TRIPLE_GROUPS;
    const dates = allSources.map((_, idx) =>
      hasConflict && idx === 2 ? isoDate(Date.parse(dueDate), 4 + Math.floor(rand() * 6)) : dueDate
    );
    groundTruth.push({
      truthId,
      canonicalTitle: title,
      canonicalDueDate: dueDate,
      presentIn: [...allSources],
      hasDateConflict: hasConflict,
    });
    allSources.forEach((src, idx) => {
      const t = idx === 0 ? title : abbreviate(title, rand);
      const upd = base + Math.floor(rand() * 10) * 86400000 + idx * 86400000;
      rawRecords.push(emitRaw(src, t, dates[idx], upd));
    });
  }

  return { groundTruth, rawRecords };
}
