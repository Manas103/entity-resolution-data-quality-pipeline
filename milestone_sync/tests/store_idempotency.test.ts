import { describe, expect, it } from "vitest";
import { generateDataset } from "../src/generate.js";
import { normalize } from "../src/normalize.js";
import { MilestoneStore } from "../src/store.js";

describe("MilestoneStore idempotent upsert", () => {
  it("changes every row on first apply and 0 rows on an identical re-sync", () => {
    const { rawRecords } = generateDataset();
    const store = new MilestoneStore();

    let firstPassChanged = 0;
    for (const raw of rawRecords) {
      if (store.apply(normalize(raw))) firstPassChanged++;
    }
    expect(firstPassChanged).toBe(rawRecords.length);

    let secondPassChanged = 0;
    for (const raw of rawRecords) {
      if (store.apply(normalize(raw))) secondPassChanged++;
    }
    expect(secondPassChanged).toBe(0);
  });

  it("changes exactly 1 row when exactly 1 record's title legitimately changes", () => {
    const { rawRecords } = generateDataset();
    const store = new MilestoneStore();
    for (const raw of rawRecords) store.apply(normalize(raw));

    const mutated = normalize(rawRecords[0]);
    mutated.title = `${mutated.title} (renamed)`;
    const changed = store.apply(mutated);
    expect(changed).toBe(true);

    let noOpPassChanged = 0;
    for (const raw of rawRecords.slice(1)) {
      if (store.apply(normalize(raw))) noOpPassChanged++;
    }
    expect(noOpPassChanged).toBe(0);
  });
});
