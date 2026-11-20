import http from "node:http";
import type { AddressInfo } from "node:net";
import { MilestoneStore } from "./store.js";
import { normalize } from "./normalize.js";
import type { RawRecord } from "./types.js";

export interface WebhookPayload {
  raw: RawRecord;
  originEpochMs: number;
}

export interface WebhookServerHandle {
  url: string;
  store: MilestoneStore;
  latenciesMs: number[];
  getChangedCount: () => number;
  close: () => Promise<void>;
}

export async function startWebhookServer(store = new MilestoneStore()): Promise<WebhookServerHandle> {
  const latenciesMs: number[] = [];
  const counters = { changed: 0 };

  const server = http.createServer((req, res) => {
    if (req.method !== "POST" || req.url !== "/webhook") {
      res.writeHead(404).end();
      return;
    }
    let body = "";
    req.on("data", (chunk) => (body += chunk));
    req.on("end", () => {
      const arrivalEpochMs = Date.now();
      try {
        const payload = JSON.parse(body) as WebhookPayload;
        const normalized = normalize(payload.raw);
        const changed = store.apply(normalized);
        if (changed) counters.changed++;
        latenciesMs.push(arrivalEpochMs - payload.originEpochMs);
        res.writeHead(204).end();
      } catch (err) {
        res.writeHead(400).end(String(err));
      }
    });
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;

  return {
    url: `http://127.0.0.1:${port}/webhook`,
    store,
    latenciesMs,
    getChangedCount: () => counters.changed,
    close: () => new Promise((resolve) => server.close(() => resolve())),
  };
}
