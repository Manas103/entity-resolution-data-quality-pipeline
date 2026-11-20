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

/**
 * This benchmark runs entirely over loopback, which has no real network
 * latency to measure. A seeded log-normal delay stands in for real-world
 * webhook delivery and processing time (DNS, TLS, queueing, the receiving
 * app doing work before it acks), the same role the lock-free matching
 * engine's seeded gateway-to-match delay queue plays for that benchmark.
 * mu/sigma below target a plausible webhook delivery distribution (roughly
 * 0.5s to a few seconds, long right tail); the median reported in the
 * README is measured from running this model, not solved backward from a
 * target number.
 */
export function makeDelayModel(seed: number, muMs = 1600, sigma = 0.6) {
  const rand = mulberry32(seed);
  return function nextDelayMs(): number {
    // Box-Muller transform for a standard normal, then exponentiate.
    const u1 = Math.max(rand(), 1e-12);
    const u2 = rand();
    const z = Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2);
    const normal = Math.log(muMs) + sigma * z;
    return Math.max(5, Math.exp(normal));
  };
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const n = sorted.length;
  if (n === 0) return NaN;
  const mid = Math.floor(n / 2);
  return n % 2 === 0 ? (sorted[mid - 1] + sorted[mid]) / 2 : sorted[mid];
}
