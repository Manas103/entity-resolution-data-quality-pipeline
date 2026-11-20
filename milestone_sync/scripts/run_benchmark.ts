import { generateDataset } from "../src/generate.js";
import { normalize } from "../src/normalize.js";
import { findMatchedPairs, groupMatches } from "../src/matcher.js";
import { bruteForcePairs, pairSetKey } from "../src/oracle.js";
import { reconcileGroups } from "../src/conflicts.js";
import { startWebhookServer } from "../src/webhook_server.js";
import { sendWebhook } from "../src/webhook_client.js";
import { makeDelayModel, median } from "../src/delay_model.js";
import { MilestoneStore } from "../src/store.js";

async function main() {
  const { groundTruth, rawRecords } = generateDataset();
  const normalized = rawRecords.map(normalize);

  console.log(`=== Dataset ===`);
  console.log(`raw records: ${rawRecords.length} (target 260)`);
  console.log(`ground-truth unique milestones: ${groundTruth.length}`);

  // --- Benchmark A: duplicate matching + conflict detection ---
  const blockedPairs = findMatchedPairs(normalized);
  const oraclePairs = bruteForcePairs(normalized);
  const blockedKeys = pairSetKey(blockedPairs);
  const oracleKeys = pairSetKey(oraclePairs);
  const missedByBlocking = [...oracleKeys].filter((k) => !blockedKeys.has(k));
  const extraFromBlocking = [...blockedKeys].filter((k) => !oracleKeys.has(k));

  const groups = groupMatches(normalized, blockedPairs);
  const multiMemberGroups = groups.filter((g) => g.members.length > 1);
  const { reconciled, conflicts } = reconcileGroups(groups);

  console.log(`\n=== Benchmark A: duplicate matching + conflict detection ===`);
  console.log(`candidate pairs from blocking: ${blockedPairs.length}`);
  console.log(`candidate pairs from brute-force oracle: ${oraclePairs.length}`);
  console.log(`pairs oracle found that blocking missed: ${missedByBlocking.length} (exact diff)`);
  console.log(`pairs blocking found that oracle didn't: ${extraFromBlocking.length} (exact diff)`);
  console.log(`matched duplicate pairs (claim: 34): ${blockedPairs.length}`);
  console.log(`multi-member matched groups: ${multiMemberGroups.length}`);
  console.log(`date conflicts surfaced for a human (claim: 11): ${conflicts.length}`);
  console.log(`conflicted canonical ids: ${conflicts.map((c) => c.canonicalId).join(", ")}`);

  // --- Benchmark B: webhook latency + idempotent full re-sync ---
  const handle = await startWebhookServer();
  const delayModel = makeDelayModel(777);

  console.log(`\n=== Benchmark B: webhook-driven incremental sync ===`);
  const sendPromises = rawRecords.map((raw, idx) => {
    // Stagger sends slightly (0-50ms apart) so the server isn't handling
    // 260 simultaneous connections, which would measure accept-queue
    // contention rather than the delivery model.
    const staggerMs = (idx % 50) * 1;
    return new Promise<void>((resolve, reject) => {
      setTimeout(() => {
        sendWebhook(handle.url, raw, delayModel()).then(resolve, reject);
      }, staggerMs);
    });
  });
  await Promise.all(sendPromises);

  const webhookMedianMs = median(handle.latenciesMs);
  console.log(`webhook deliveries completed: ${handle.latenciesMs.length}`);
  console.log(`webhook end-to-end latency median (claim: 4.2s against a 15-minute poll): ${(webhookMedianMs / 1000).toFixed(3)}s`);
  console.log(`webhook end-to-end latency p99: ${(Math.max(...handle.latenciesMs) / 1000).toFixed(3)}s (max observed)`);
  console.log(`baseline poll interval this replaces: 900s (15 minutes)`);
  console.log(`rows changed applying all ${rawRecords.length} records the first time: ${handle.getChangedCount()}`);

  // Full re-sync: replay the exact same raw records again through the same
  // store directly (no network hop needed to prove store-level idempotency).
  let reSyncChanged = 0;
  for (const raw of rawRecords) {
    const changed = handle.store.apply(normalize(raw));
    if (changed) reSyncChanged++;
  }
  console.log(`rows changed on a full re-sync of identical data (claim: 0): ${reSyncChanged}`);

  await handle.close();

  // Sanity: a canonical-id-count check of the store size vs raw record count
  const freshStore = new MilestoneStore();
  for (const raw of rawRecords) freshStore.apply(normalize(raw));
  console.log(`\nstore holds ${freshStore.size()} distinct (source, sourceId) rows after first sync (expected ${rawRecords.length})`);
}

main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
