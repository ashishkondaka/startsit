import { getCards, getLeague, getLeagueUsers, getPlayers, getPredictions, getProjections, getRanks, getRosters, getState, getStatus, type League } from "./data";
import { bestLineup, ELIGIBLE, leaguePoints, lineupGain, lineupTotal, pickups, startingSlots, startSitMoves, type Pickup, type Player, type Slot } from "./lineup";

export type Board = {
  league: League;
  season: number;
  week: number;
  teamName: string;
  current: Slot[];
  best: Slot[];
  currentTotal: number;
  bestTotal: number;
  moves: { start: Player[]; sit: Player[] };
  bench: Player[];
  reserve: Player[];
  pickups: Pickup[];
  alsoConsider: Pickup[];
  /** Unrostered players this league can start whose game hasn't kicked off, best projection first. */
  freeAgents: { player: Player; gain: number }[];
  /** Positions this league's lineup uses, in display order. */
  positions: string[];
  modelCoverage: { scored: number; eligible: number };
  status: Awaited<ReturnType<typeof getStatus>>;
  hasProjections: boolean;
};

const DEF_RE = /^[A-Z]{2,3}$/;

export async function buildBoard(leagueId: string, userId: string): Promise<Board | { error: string }> {
  const [state, league, rosters, users] = await Promise.all([getState(), getLeague(leagueId), getRosters(leagueId), getLeagueUsers(leagueId)]);
  if (!league || !rosters) return { error: "Sleeper didn't return this league. Check the link, or try again in a minute." };
  const mine = rosters.find((r) => r.owner_id === userId || (r.co_owners ?? []).includes(userId));
  if (!mine) return { error: "This account doesn't have a team in this league." };
  if (!state || state.season_type !== "regular") return { error: "Recommendations run during the NFL regular season." };

  const season = Number(league.season);
  const week = Number(state.week);
  const rosterIds = (mine.players ?? []).map(String);
  const rostered = new Set(rosters.flatMap((r) => (r.players ?? []).map(String)));

  const [projections, predictions, cards, names, ranks, status] = await Promise.all([
    getProjections(season, week), getPredictions(season, week), getCards(season, week),
    getPlayers(rosterIds), getRanks(), getStatus(),
  ]);

  const proj = new Map(projections.map((p) => [p.sleeper_id, p]));
  const card = new Map(cards.map((c) => [c.sleeper_id, c]));
  // a prediction only counts if it was made from the card as it stands now
  const pred = new Map(predictions.filter((p) => card.get(p.sleeper_id)?.state_hash === p.state_hash).map((p) => [p.sleeper_id, p]));
  const info = new Map(names.map((n) => [n.sleeper_id, n]));
  const rank = new Map(ranks.map((r) => [r.sleeper_id, r.search_rank]));
  const now = Date.now();

  const toPlayer = (id: string): Player => {
    const pr = proj.get(id);
    const nm = info.get(id);
    const c = card.get(id);
    const pd = pred.get(id);
    return {
      id,
      name: pr?.name ?? nm?.name ?? id,
      pos: pr?.position ?? nm?.position ?? (DEF_RE.test(id) ? "DEF" : "?"),
      team: pr?.team ?? nm?.team ?? (DEF_RE.test(id) ? id : null),
      opp: pr?.opponent ?? null,
      injury: pr?.injury_status ?? nm?.injury_status ?? null,
      proj: pr ? leaguePoints(pr.stats, league.scoring_settings) : 0,
      pStart: pd?.p_start ?? null,
      tier: pd?.tier ?? null,
      started: c?.kickoff ? Date.parse(c.kickoff) <= now : false,
      rank: rank.get(id) ?? nm?.search_rank ?? null,
      injuryFinal: c?.injury_final ?? null,
      reportDue: c?.kickoff ? finalReportDay(c.kickoff) : null,
    };
  };

  const slots = startingSlots(league.roster_positions);
  const reserveIds = new Set((mine.reserve ?? []).map(String));
  const roster = rosterIds.map(toPlayer);
  const byId = new Map(roster.map((p) => [p.id, p]));
  const starters = (mine.starters ?? []).map(String);
  const current: Slot[] = slots.map((slot, index) => ({ index, slot, player: byId.get(starters[index]) ?? null }));
  const locked = new Map(current.filter((s) => s.player?.started).map((s) => [s.index, s.player!]));
  const active = roster.filter((p) => !reserveIds.has(p.id));
  const best = bestLineup(slots, active, locked);
  const bestIds = new Set(best.lineup.map((s) => s.player?.id));

  const freeAgents = projections.filter((p) => !rostered.has(p.sleeper_id)).map((p) => toPlayer(p.sleeper_id));
  const nonIrSlots = league.roster_positions.filter((s) => s !== "IR" && s !== "TAXI").length;
  const recs = pickups({ slots, roster, reserveIds, freeAgents, locked, rosterSize: nonIrSlots, limit: 30 });
  // one headline pickup per position; the rest are alternatives
  const seen = new Set<string>();
  const headline: Pickup[] = [];
  const also: Pickup[] = [];
  for (const r of recs) (seen.has(r.add.pos) ? also : (seen.add(r.add.pos), headline)).push(r);

  const startable = new Set(slots.flatMap((s) => ELIGIBLE[s] ?? []));
  const faBoard = freeAgents
    .filter((p) => startable.has(p.pos) && !p.started)
    .map((player) => ({ player, gain: lineupGain(slots, active, locked, player, best.total) }))
    .sort((a, b) => b.player.proj - a.player.proj);

  const owner = users?.find((u) => u.user_id === mine.owner_id);
  const skill = active.filter((p) => ["QB", "RB", "WR", "TE"].includes(p.pos) && p.proj > 0);
  return {
    league, season, week,
    teamName: owner?.display_name ?? "Your team",
    current, best: best.lineup,
    currentTotal: lineupTotal(current), bestTotal: best.total,
    moves: startSitMoves(current, best.lineup),
    bench: active.filter((p) => !bestIds.has(p.id)).sort((a, b) => b.proj - a.proj),
    reserve: roster.filter((p) => reserveIds.has(p.id)),
    pickups: headline.slice(0, 4),
    alsoConsider: also.slice(0, 6),
    freeAgents: faBoard,
    positions: ["QB", "RB", "WR", "TE", "K", "DEF"].filter((p) => startable.has(p)),
    modelCoverage: { scored: skill.filter((p) => p.pStart != null).length, eligible: skill.length },
    status,
    hasProjections: projections.length > 0,
  };
}

/** Weekday a club's final injury report is due: the day before a Thursday game, otherwise two days before. */
export function finalReportDay(kickoff: string): string {
  const day = (d: Date) => new Intl.DateTimeFormat("en-US", { weekday: "long", timeZone: "America/New_York" }).format(d);
  const k = new Date(kickoff);
  const back = day(k) === "Thursday" ? 1 : 2;
  return day(new Date(k.getTime() - back * 86400000));
}
