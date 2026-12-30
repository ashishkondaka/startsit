import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { leaguePoints, bestLineup, injuryNote, lineupGain, pickups, startingSlots, startSitMoves, type Player } from "../lib/lineup.ts";

const fx = JSON.parse(readFileSync(new URL("./fixtures/league_ppr_wk14.json", import.meta.url), "utf8"));
const byId = new Map<string, any>(fx.projections.map((p: any) => [p.id, p]));
// stand-in for Sleeper's overall rank: projection order; unprojected (bye/injured) players treated as valuable
const rankOf = new Map<string, number>(fx.projections.map((p: any, i: number) => [p.id, i + 1]));
const toPlayer = (id: string): Player => {
  const p = byId.get(id);
  return { id, name: p?.name ?? id, pos: p?.pos ?? (/^[A-Z]{2,3}$/.test(id) ? "DEF" : "?"), team: p?.team ?? null, opp: p?.opp ?? null,
    injury: p?.injury ?? null, proj: p ? leaguePoints(p.stats, fx.scoring) : 0, pStart: null, tier: null, started: false, rank: rankOf.get(id) ?? 50 };
};

// 1. scoring matches Sleeper's PPR totals for skill players
let maxDiff = 0;
for (const p of fx.projections.filter((p: any) => ["QB", "RB", "WR", "TE"].includes(p.pos) && p.stats.pts_ppr > 5)) {
  maxDiff = Math.max(maxDiff, Math.abs(leaguePoints(p.stats, fx.scoring) - p.stats.pts_ppr));
}
console.log("max scoring diff vs Sleeper pts_ppr:", maxDiff.toFixed(2));
assert.ok(maxDiff < 2.5);

// 2. lineup
const slots = startingSlots(fx.roster_positions);
const roster = fx.rosters[fx.mine_index].map(toPlayer);
const current = slots.map((slot: string, i: number) => ({ index: i, slot, player: roster.find((p: Player) => p.id === fx.my_starters[i]) ?? null }));
const best = bestLineup(slots, roster);
const curTotal = current.reduce((t: number, s: any) => t + (s.player?.proj ?? 0), 0);
console.log("\nCurrent lineup:", curTotal.toFixed(1), "pts");
for (const s of best.lineup) console.log(`  ${s.slot.padEnd(5)} ${(s.player?.name ?? "-").padEnd(22)} ${s.player?.pos ?? ""} ${s.player?.proj.toFixed(1) ?? ""}`);
console.log("Best lineup:", best.total.toFixed(1), "pts");
assert.ok(best.total >= curTotal - 0.01, "best lineup should never be worse than current");
const moves = startSitMoves(current, best.lineup);
console.log("Start:", moves.start.map((p) => p.name), "Sit:", moves.sit.map((p) => p.name));

// 3. eligibility respected
for (const s of best.lineup) if (s.player) assert.ok({ QB: ["QB"], RB: ["RB"], WR: ["WR"], TE: ["TE"], K: ["K"], DEF: ["DEF"], FLEX: ["RB", "WR", "TE"] }[s.slot as "QB"]!.includes(s.player.pos), `${s.player.name} in ${s.slot}`);

// 4. free agents
const rostered = new Set<string>(fx.rosters.flat());
const fas = fx.projections.filter((p: any) => !rostered.has(p.id)).map((p: any) => toPlayer(p.id));
const recs = pickups({ slots, roster, reserveIds: new Set(fx.my_reserve), freeAgents: fas, locked: new Map(), rosterSize: fx.roster_positions.length });
console.log("\nPickups:");
for (const r of recs) console.log(`  +${r.gain.toFixed(1)}  add ${r.add.name} (${r.add.pos} ${r.add.proj.toFixed(1)})  drop ${r.drop?.name ?? "-"} (${r.drop?.proj.toFixed(1)}, rank ${r.drop?.rank})  replaces ${r.replaces?.name ?? "-"} ${r.dropNote ?? ""}`);
for (const r of recs) {
  assert.ok(!rostered.has(r.add.id), "pickup must be a free agent");
  assert.ok(r.drop && roster.some((p: Player) => p.id === r.drop!.id), "drop must be on my roster");
  if (r.drop!.proj === 0) assert.notEqual(r.drop!.rank, 50, "never drop a valuable player just because he's on bye");
  const after = bestLineup(slots, [...roster.filter((p: Player) => p.id !== r.drop!.id), r.add]);
  assert.ok(Math.abs(after.total - r.newTotal) < 0.01, "dropping the suggested player must not lower the new lineup");
}
// 5. locked starter stays put
const locked = new Map([[0, roster.find((p: Player) => p.id === fx.my_starters[0])!]]);
const withLock = bestLineup(slots, roster, locked);
assert.equal(withLock.lineup[0].player?.id, fx.my_starters[0]);

// 6. injuries: a Doubtful starter is replaced, a Questionable one stays but is flagged until the final report
const topStarter = best.lineup.find((s) => s.player && ["RB", "WR", "TE"].includes(s.player.pos))!.player!;
const doubtful = roster.map((p: Player) => (p.id === topStarter.id ? { ...p, injury: "Doubtful" } : p));
assert.ok(!bestLineup(slots, doubtful).lineup.some((s) => s.player?.id === topStarter.id), "Doubtful player must not be suggested");
const questionable = roster.map((p: Player) => (p.id === topStarter.id ? { ...p, injury: "Questionable" } : p));
assert.ok(bestLineup(slots, questionable).lineup.some((s) => s.player?.id === topStarter.id), "Questionable player stays in");
assert.deepEqual(injuryNote({ ...topStarter, injury: "Questionable", injuryFinal: false, reportDue: "Friday" }),
  { text: "Questionable, final report due Friday", warn: true });
assert.deepEqual(injuryNote({ ...topStarter, injury: "Questionable", injuryFinal: true }), { text: "Questionable on final report", warn: true });
assert.equal(injuryNote({ ...topStarter, injury: null }), null);
const fasDoubtful = fas.map((p: Player) => ({ ...p, injury: "Doubtful" }));
assert.equal(pickups({ slots, roster, reserveIds: new Set(fx.my_reserve), freeAgents: fasDoubtful, locked: new Map(), rosterSize: fx.roster_positions.length }).length, 0,
  "Doubtful free agents are never suggested");

// 7. free-agent tab: the gain shown for a free agent matches the pickup recommendation, and is never negative
for (const r of recs) assert.ok(Math.abs(lineupGain(slots, roster, new Map(), r.add, best.total) - r.gain) < 0.01, `gain for ${r.add.name}`);
const gains = fas.map((p: Player) => lineupGain(slots, roster, new Map(), p, best.total));
assert.ok(gains.every((g: number) => g >= 0), "gain is never negative");
assert.ok(gains.some((g: number) => g === 0), "most free agents would not start");
assert.equal(lineupGain(slots, roster, new Map(), { ...recs[0].add, injury: "Doubtful" }, best.total), 0, "a Doubtful free agent adds nothing");
assert.equal(lineupGain(slots, roster, new Map(), { ...recs[0].add, started: true }, best.total), 0, "a free agent whose game started adds nothing");

console.log("\nall checks passed");

// matchup simulation
{
  const { simulate, outcome } = await import("../lib/simulate.ts");
  const team = (boost: number) => [
    { pos: "QB", proj: 19 + boost }, { pos: "RB", proj: 15 + boost }, { pos: "RB", proj: 11 }, { pos: "WR", proj: 16 }, { pos: "WR", proj: 12 },
    { pos: "TE", proj: 9 }, { pos: "WR", proj: 10 }, { pos: "K", proj: 8 }, { pos: "DEF", proj: 7 },
  ];
  const even = simulate(team(0), team(0), 20000, 7);
  const better = simulate(team(4), team(0), 20000, 7);
  console.log("\nsim: even", even.winA.toFixed(3), "range", even.a.p10, even.a.median, even.a.p90, "| +8 pts", better.winA.toFixed(3));
  assert.ok(Math.abs(even.winA - 0.5) < 0.02, "equal teams should be a coin flip");
  assert.ok(better.winA > 0.56 && better.winA < 0.72, "a few points of projection should help, not decide it");
  assert.deepEqual(simulate(team(0), team(0), 2000, 3), simulate(team(0), team(0), 2000, 3), "same seed, same answer");
  // a finished game has no uncertainty left
  const done = simulate([{ pos: "RB", proj: 12, soFar: 20, remaining: 0 }], [{ pos: "RB", proj: 12, soFar: 5, remaining: 0 }], 500, 1);
  assert.equal(done.winA, 1);
  assert.equal(done.a.median, 20);
  // spread check against the fit: a 15-point WR lands near 14.4 with a 10-90 range of roughly 4 to 27
  const wr = simulate([{ pos: "WR", proj: 15 }], [{ pos: "WR", proj: 15 }], 20000, 5);
  console.log("sim: WR proj 15 ->", wr.a.p10, wr.a.median, wr.a.p90, "mean", wr.a.mean, "fit", outcome("WR", 15));
  assert.ok(Math.abs(wr.a.mean - outcome("WR", 15).mean) < 0.3);
  assert.ok(wr.a.p10 > 2.5 && wr.a.p10 < 6.5 && wr.a.p90 > 23 && wr.a.p90 < 29);
}

// playoff bracket wording, on a real 6-team bracket (round 1 done, semifinals open)
{
  const { stageName, nextRound } = await import("../lib/bracket.ts");
  const wb: any[] = [
    { m: 1, r: 1, l: 4, w: 10, t1: 4, t2: 10 }, { m: 2, r: 1, l: 9, w: 1, t1: 9, t2: 1 },
    { m: 3, r: 2, l: null, w: null, t1: 6, t2: 10, t2_from: { w: 1 } }, { m: 4, r: 2, l: null, w: null, t1: 2, t2: 1, t2_from: { w: 2 } },
    { p: 5, m: 5, r: 2, l: null, w: null, t1: 4, t2: 9, t2_from: { l: 2 }, t1_from: { l: 1 } },
    { p: 1, m: 6, r: 3, l: null, w: null, t1: null, t2: null, t2_from: { w: 4 }, t1_from: { w: 3 } },
    { p: 3, m: 7, r: 3, l: null, w: null, t1: null, t2: null, t2_from: { l: 4 }, t1_from: { l: 3 } },
  ];
  const name = (id: number) => `T${id}`;
  assert.equal(stageName(wb[2], wb, true), "Semifinal");
  assert.equal(stageName(wb[5], wb, true), "Championship");
  assert.equal(stageName(wb[4], wb, true), "5th-place game");
  const note = nextRound(wb[2], wb, true, 18, name);
  console.log("\nbracket:", note);
  assert.ok(note.includes("Win and you play the winner of T2 vs T1 in the championship"));
  assert.ok(note.includes("lose and you play the loser of T2 vs T1 in the 3rd-place game"));
  assert.ok(nextRound(wb[5], wb, true, 19, name).includes("last of the season"));
}

// playoff rounds: the bracket lags a finished week, so the next round is resolved from that week's points
{
  const { resolveRound, roundOfWeek, weeksOfRound, stageName } = await import("../lib/bracket.ts");
  const wb: any[] = [
    { m: 1, r: 1, l: 4, w: 10, t1: 4, t2: 10 }, { m: 2, r: 1, l: 9, w: 1, t1: 9, t2: 1 },
    { m: 3, r: 2, l: null, w: null, t1: 6, t2: 10, t2_from: { w: 1 } }, { m: 4, r: 2, l: null, w: null, t1: 2, t2: 1, t2_from: { w: 2 } },
    { p: 5, m: 5, r: 2, l: null, w: null, t1: 4, t2: 9, t2_from: { l: 2 }, t1_from: { l: 1 } },
    { p: 1, m: 6, r: 3, l: null, w: null, t1: null, t2: null, t2_from: { w: 4 }, t1_from: { w: 3 } },
    { p: 3, m: 7, r: 3, l: null, w: null, t1: null, t2: null, t2_from: { l: 4 }, t1_from: { l: 3 } },
  ];
  assert.equal(roundOfWeek(17, 15, 0, 3), 3);
  assert.equal(roundOfWeek(18, 15, 0, 3), null);
  assert.deepEqual(weeksOfRound(3, 15, 1, 3), [17, 18]);
  assert.deepEqual(weeksOfRound(2, 15, 2, 3), [17, 18]);
  const pts: Record<number, number> = { 6: 109.9, 10: 116.4, 2: 120.3, 1: 96.6 };   // last week's scores
  const byPoints = (_g: any, a: number, b: number) => (pts[a] > pts[b] ? { w: a, l: b } : { w: b, l: a });
  const r3 = resolveRound(wb, 3, byPoints);
  const final = r3.find((g: any) => g.game.p === 1)!;
  console.log("\nbracket round 3:", r3.map((g: any) => `${stageName(g.game, wb, true)}: ${g.t1} vs ${g.t2}${g.provisional ? " (provisional)" : ""}`).join("; "));
  assert.deepEqual([final.t1, final.t2, final.provisional], [10, 2, true]);
  assert.deepEqual(r3.find((g: any) => g.game.p === 3) && [r3.find((g: any) => g.game.p === 3)!.t1, r3.find((g: any) => g.game.p === 3)!.t2], [6, 1]);
  // before last week's games were played, the final's teams are unknown
  const early = resolveRound(wb, 3, () => null).find((g: any) => g.game.p === 1)!;
  assert.deepEqual([early.t1, early.t2], [null, null]);
}
