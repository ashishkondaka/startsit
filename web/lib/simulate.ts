// Matchup simulation: how a week could go, given each starter's projection. Pure functions, no I/O.
//
// A projection is the middle of a wide range. These numbers say how wide, fitted on 27,110 player-weeks
// (2021 to 2026 week 15) of Sleeper projections against what the player then scored (PPR):
//   typical score = m0 + m1 * projection      spread (standard deviation) = s0 + s1 * projection
// Quarterbacks land under their projection on average; the others land close to it.
// Kickers and defenses have no fitted history here, so their spread is an assumption.
const FIT: Record<string, { m0: number; m1: number; s0: number; s1: number }> = {
  QB: { m0: 1.76, m1: 0.749, s0: 5.47, s1: 0.116 },
  RB: { m0: 0.45, m1: 0.948, s0: 3.54, s1: 0.298 },
  WR: { m0: 0.04, m1: 0.958, s0: 3.76, s1: 0.303 },
  TE: { m0: 0.63, m1: 0.885, s0: 3.33, s1: 0.313 },
  K: { m0: 0, m1: 1, s0: 4.5, s1: 0 },    // assumed
  DEF: { m0: 0, m1: 1, s0: 6.5, s1: 0 },  // assumed
};

export type SimPlayer = {
  pos: string;
  proj: number;      // projected points for the whole game, in the league's scoring
  soFar?: number;    // points already scored (game started)
  remaining?: number; // share of his game still to play, 1 = not started, 0 = final
};

export type SimSide = { p10: number; median: number; p90: number; mean: number };
export type SimResult = { winA: number; a: SimSide; b: SimSide; runs: number };

/** Typical score and spread for a projection. */
export function outcome(pos: string, proj: number): { mean: number; sd: number } {
  const f = FIT[pos] ?? FIT.WR;
  return { mean: Math.max(0, f.m0 + f.m1 * proj), sd: f.s0 + f.s1 * proj };
}

function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function sampler(seed: number) {
  const u = rng(seed);
  const normal = () => {
    let x = 0;
    while (x === 0) x = u();
    return Math.sqrt(-2 * Math.log(x)) * Math.cos(2 * Math.PI * u());
  };
  // gamma: never negative and skewed toward big games, like real fantasy scores
  const gamma = (k: number): number => {
    if (k < 1) return gamma(k + 1) * Math.pow(u() || 1e-12, 1 / k);
    const d = k - 1 / 3;
    const c = 1 / Math.sqrt(9 * d);
    for (;;) {
      const x = normal();
      const v = Math.pow(1 + c * x, 3);
      if (v <= 0) continue;
      const w = u();
      if (Math.log(w || 1e-12) < 0.5 * x * x + d - d * v + d * Math.log(v)) return d * v;
    }
  };
  return (p: SimPlayer): number => {
    const rem = p.remaining ?? 1;
    const base = p.soFar ?? 0;
    if (rem <= 0 || p.proj <= 0) return base;
    const o = outcome(p.pos, p.proj);
    const mean = o.mean * rem;
    const sd = o.sd * Math.sqrt(rem);
    if (p.pos === "DEF") return base + Math.max(-4, mean + sd * normal()); // defenses can go negative
    if (mean <= 0) return base;
    return base + gamma((mean / sd) ** 2) * ((sd * sd) / mean);
  };
}

const pick = (sorted: Float64Array, q: number) => sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))];

function summary(xs: Float64Array): SimSide {
  const s = Float64Array.from(xs).sort();
  let sum = 0;
  for (const x of s) sum += x;
  const r = (x: number) => Math.round(x * 10) / 10;
  return { p10: r(pick(s, 0.1)), median: r(pick(s, 0.5)), p90: r(pick(s, 0.9)), mean: r(sum / s.length) };
}

/**
 * Play the week `runs` times. Each starter scores independently around his projection (teammates and
 * opponents in the same NFL game are treated as unrelated, which slightly understates swings).
 * The same seed always gives the same answer, so the number doesn't flicker between page loads.
 */
export function simulate(a: SimPlayer[], b: SimPlayer[], runs = 20000, seed = 1): SimResult {
  const draw = sampler(seed);
  const ta = new Float64Array(runs);
  const tb = new Float64Array(runs);
  let wins = 0;
  for (let i = 0; i < runs; i++) {
    let x = 0;
    let y = 0;
    for (const p of a) x += draw(p);
    for (const p of b) y += draw(p);
    ta[i] = x;
    tb[i] = y;
    wins += x > y ? 1 : x === y ? 0.5 : 0;
  }
  return { winA: wins / runs, a: summary(ta), b: summary(tb), runs };
}

export function seedOf(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return h >>> 0;
}
