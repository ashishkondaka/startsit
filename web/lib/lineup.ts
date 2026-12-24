// Lineup optimizer and free-agent recommendations. Pure functions: no I/O.

export type Player = {
  id: string;
  name: string;
  pos: string;
  team: string | null;
  opp: string | null;
  injury: string | null;
  proj: number; // projected points in this league's scoring
  pStart: number | null; // model probability of a starter-level week (QB/RB/WR/TE only)
  tier: number | null;
  started: boolean; // game already kicked off
  rank: number | null; // Sleeper's overall player rank (lower = more valuable); used to pick sensible drops
  injuryFinal?: boolean | null; // the club's final injury report (with game designations) is out
  reportDue?: string | null; // weekday the final report is due, e.g. "Friday"
};

export type Slot = { index: number; slot: string; player: Player | null };

export const OUT = new Set(["Out", "IR", "PUP", "Sus", "NA", "COV", "DNR"]);
// never suggested as a starter or a pickup: ruled out, on a reserve list, or Doubtful (rarely plays)
export const NO_START = new Set([...OUT, "Doubtful"]);

export const ELIGIBLE: Record<string, string[]> = {
  QB: ["QB"], RB: ["RB"], WR: ["WR"], TE: ["TE"], K: ["K"], DEF: ["DEF"],
  FLEX: ["RB", "WR", "TE"],
  WRRB_FLEX: ["RB", "WR"],
  REC_FLEX: ["WR", "TE"],
  SUPER_FLEX: ["QB", "RB", "WR", "TE"],
};

const NON_STARTING = new Set(["BN", "IR", "TAXI"]);

export function startingSlots(rosterPositions: string[]): string[] {
  return rosterPositions.filter((s) => !NON_STARTING.has(s));
}

/** Points for one player's projected stats under a league's scoring settings. */
export function leaguePoints(stats: Record<string, number>, scoring: Record<string, number>): number {
  let pts = 0;
  for (const [k, v] of Object.entries(stats)) {
    const w = scoring[k];
    if (w && typeof v === "number") pts += v * w;
  }
  if (pts === 0) {
    // fall back to Sleeper's own totals for players whose stat keys don't map (rare)
    const rec = scoring.rec ?? 0;
    const fallback = rec >= 1 ? stats.pts_ppr : rec >= 0.5 ? stats.pts_half_ppr : stats.pts_std;
    if (typeof fallback === "number") pts = fallback;
  }
  return Math.round(pts * 100) / 100;
}

export function available(p: Player): boolean {
  return !NO_START.has(p.injury ?? "") && p.proj > 0;
}

/** Short injury tag for the board; `warn` marks a Questionable player whose final report isn't out yet. */
export function injuryNote(p: Player): { text: string; warn: boolean } | null {
  if (!p.injury) return null;
  if (p.injury === "Doubtful") return { text: "Doubtful, not suggested", warn: false };
  if (p.injury === "Questionable") {
    return p.injuryFinal
      ? { text: "Questionable on final report", warn: true }
      : { text: `Questionable, final report ${p.reportDue ? `due ${p.reportDue}` : "later this week"}`, warn: true };
  }
  return { text: p.injury, warn: false };
}

/**
 * Best lineup by projected points. Locked slots (a starter whose game has kicked off) stay as they are;
 * players whose game started while on the bench can't be moved in.
 * Fills the most restrictive slots first, which is optimal for the standard Sleeper slot types.
 */
export function bestLineup(slots: string[], roster: Player[], locked: Map<number, Player> = new Map()): { lineup: Slot[]; total: number } {
  const used = new Set<string>([...locked.values()].map((p) => p.id));
  const lineup: Slot[] = slots.map((slot, index) => ({ index, slot, player: locked.get(index) ?? null }));
  const pool = roster.filter((p) => !used.has(p.id) && !p.started && available(p)).sort((a, b) => b.proj - a.proj);
  const order = lineup.filter((s) => !s.player).sort((a, b) => (ELIGIBLE[a.slot]?.length ?? 99) - (ELIGIBLE[b.slot]?.length ?? 99));
  for (const s of order) {
    const elig = ELIGIBLE[s.slot] ?? [];
    const pick = pool.find((p) => !used.has(p.id) && elig.includes(p.pos));
    if (pick) {
      s.player = pick;
      used.add(pick.id);
    }
  }
  const total = lineup.reduce((t, s) => t + (s.player && available(s.player) ? s.player.proj : 0), 0);
  return { lineup, total: Math.round(total * 100) / 100 };
}

export function lineupTotal(lineup: Slot[]): number {
  return Math.round(lineup.reduce((t, s) => t + (s.player && available(s.player) ? s.player.proj : 0), 0) * 100) / 100;
}

/** Points a free agent would add to this week's best lineup; 0 when he wouldn't start or can't be used. */
export function lineupGain(slots: string[], active: Player[], locked: Map<number, Player>, fa: Player, baseTotal: number): number {
  if (!available(fa) || fa.started) return 0;
  const next = bestLineup(slots, [...active, fa], locked);
  return Math.max(0, Math.round((next.total - baseTotal) * 100) / 100);
}

export type Pickup = {
  add: Player;
  drop: Player | null;
  gain: number;
  newTotal: number;
  replaces: Player | null; // who leaves the starting lineup
  modelNote: string | null;
  dropNote: string | null;
};

/**
 * Free agents that raise this week's best projected lineup.
 * Drop suggestion: the lowest-projected bench player who isn't in the new lineup (never IR, never a player
 * whose game already started). If the roster has an open spot, no drop is needed.
 */
export function pickups(opts: {
  slots: string[];
  roster: Player[];
  reserveIds: Set<string>;
  freeAgents: Player[];
  locked: Map<number, Player>;
  rosterSize: number;
  minGain?: number;
  limit?: number;
}): Pickup[] {
  const { slots, roster, reserveIds, freeAgents, locked, rosterSize, minGain = 0.5, limit = 6 } = opts;
  const active = roster.filter((p) => !reserveIds.has(p.id));
  const base = bestLineup(slots, active, locked);
  const baseStarters = new Set(base.lineup.map((s) => s.player?.id).filter(Boolean) as string[]);
  const openSpot = active.length < rosterSize;
  const startable = new Set(slots.flatMap((s) => ELIGIBLE[s] ?? []));

  const candidates = freeAgents
    .filter((p) => startable.has(p.pos) && available(p) && !p.started)
    .sort((a, b) => b.proj - a.proj)
    .slice(0, 60);

  const out: Pickup[] = [];
  for (const fa of candidates) {
    const next = bestLineup(slots, [...active, fa], locked);
    const gain = Math.round((next.total - base.total) * 100) / 100;
    if (gain < minGain) continue;
    const nextIds = new Set(next.lineup.map((s) => s.player?.id).filter(Boolean) as string[]);
    const replaces = base.lineup.map((s) => s.player).find((p) => p && !nextIds.has(p.id)) ?? null;
    let drop: Player | null = null;
    let dropNote: string | null = null;
    if (!openSpot) {
      if ((fa.pos === "K" || fa.pos === "DEF") && replaces?.pos === fa.pos) {
        drop = replaces; // streaming a kicker or defense: swap out the one being replaced
      } else {
        const options = active.filter((p) => !nextIds.has(p.id) && !p.started);
        drop = options.sort((a, b) => (b.rank ?? 1e9) - (a.rank ?? 1e9) || a.proj - b.proj)[0] ?? null;
      }
      if (!drop) continue;
      if (drop.rank != null && fa.rank != null && drop.rank < fa.rank && drop.pos !== "K" && drop.pos !== "DEF") {
        dropNote = `Only a one-week gain: ${drop.name} ranks higher overall`;
      }
    }
    out.push({ add: fa, drop, gain, newTotal: next.total, replaces, modelNote: modelNote(fa, replaces), dropNote });
  }
  return out.sort((a, b) => b.gain - a.gain).slice(0, limit);
}

function modelNote(fa: Player, replaced: Player | null): string | null {
  if (fa.pStart == null) return null;
  if (replaced?.pStart != null) {
    const d = fa.pStart - replaced.pStart;
    if (d >= 0.08) return "Model agrees";
    if (d <= -0.08) return "Model prefers who you have";
    return "Model sees them as even";
  }
  return fa.pStart >= 0.5 ? "Model agrees" : fa.pStart < 0.35 ? "Model is skeptical" : null;
}

/** Who to move into and out of the lineup currently set in Sleeper (slot reshuffles don't count). */
export function startSitMoves(current: Slot[], best: Slot[]): { start: Player[]; sit: Player[] } {
  const cur = new Map(current.filter((s) => s.player).map((s) => [s.player!.id, s.player!]));
  const nxt = new Map(best.filter((s) => s.player).map((s) => [s.player!.id, s.player!]));
  return {
    start: [...nxt.values()].filter((p) => !cur.has(p.id)),
    sit: [...cur.values()].filter((p) => !nxt.has(p.id)),
  };
}
