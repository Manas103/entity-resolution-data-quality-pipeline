import { describe, expect, it } from "vitest";
import { generateDataset } from "../src/generate.js";
import { startWebhookServer } from "../src/webhook_server.js";
import { sendWebhook } from "../src/webhook_client.js";
import { makeDelayModel, median } from "../src/delay_model.js";

describe("webhook delivery", () => {
  it("applies a real HTTP POST to the store and records end-to-end latency", async () => {
    const handle = await startWebhookServer();
    const { rawRecords } = generateDataset();
    const delayModel = makeDelayModel(1);
    const sample = rawRecords.slice(0, 20);

    await Promise.all(sample.map((raw) => sendWebhook(handle.url, raw, delayModel())));

    expect(handle.latenciesMs.length).toBe(20);
    expect(handle.getChangedCount()).toBe(20);
    for (const latency of handle.latenciesMs) {
      expect(latency).toBeGreaterThan(0);
    }
    expect(median(handle.latenciesMs)).toBeGreaterThan(0);

    await handle.close();
  }, 20000);
});
