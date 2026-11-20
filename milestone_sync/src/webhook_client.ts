import type { RawRecord } from "./types.js";
import { sleep } from "./delay_model.js";
import type { WebhookPayload } from "./webhook_server.js";

export async function sendWebhook(url: string, raw: RawRecord, delayMs: number): Promise<void> {
  const originEpochMs = Date.now();
  await sleep(delayMs);
  const payload: WebhookPayload = { raw, originEpochMs };
  const res = await fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`webhook POST failed: ${res.status}`);
}
