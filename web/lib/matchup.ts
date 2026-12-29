import {
  getBracket, getCards, getLeague, getLeagueUsers, getMatchups, getPlayers, getProjections, getRosters, getSleeperProjections, getState,
  getWeekProjections, type BracketGame, type League, type MatchupRow, type ProjectionRow, type Roster,
} from "./data";
import { available, bestLineup, leaguePoints, startingSlots, type Player, type Slot } from "./lineup";
import { nextRound, stageName } from "./bracket";
import { seedOf, simulate, type SimPlayer, type SimResult } from "./simulate";

const DEF_RE = /^[A-Z]{2,3}$/;
const GAME_MS = 3.3 * 3600 * 1000; // a game takes about 3 hours 20 minutes of clock time

/** One starter in a matchup: who, what he's projected for, and what he has scored. */
export type Line = { slot: string; player: Player | null; points: number | null; remaining: number };
export type Side = { rosterId: number; name: string; record: string | null; lines: Line[]; total: number; soFar: number; isMe: boolean };
export type Pairing = { a: { name: string; points: number }; b: { name: string; points: number } | null; mine: boolean };

export type MatchupView = {
  league: League;
  week: number;
  weeks: { week: number; label: string }[];
  /** final: the week is over. live: this week, games may be under way. ahead: a later week. */
  phase: "final" | "live" | "ahead";
  me: Side | null;
  opp: Side | null;
  /** Why there is no opponent to show, when there isn't one. */
  note: string | null;
  /** Playoff round, when the pairing comes from the bracket: "Championship", "Semifinal", ... */
  stage: string | null;
  sim: SimResult | null;       // lineups as they are set (or best lineups for a later week)
  simBest: SimResult | null;   // your best lineup against their lineup as set, when that differs
  myBest: Side | null;
  league_scores: Pairing[];
  hasProjections: boolean;
};

export async function buildMatchup(leagueId: string, userId: string, askWeek?: number): Promise<MatchupView | { error: string }> {
  const [state, league, rosters, users] = await Promise.all([getState(), getLeague(leagueId), getRosters(leagueId), getLeagueUsers(leagueId)]);
  if (!league || !rosters) return { error: "Sleeper didn't return this league. Check the link, or try again in a minute." };
  const mine = rosters.find((r) => r.owner_id === userId || (r.co_owners ?? []).includes(userId));
  if (!mine) return { error: "This account doesn't have a team in this league." };
  if (!state || state.season_type !== "regular") return { error: "Matchups run during the NFL regular season." };

  const season = Number(league.season);
  const cur = Number(state.week);
  const weeks = [
    { week: cur - 1, label: "Last week" }, { week: cur, label: "This week" }, { week: cur + 1, label: "Next week" },
  ].filter((w) => w.week >= 1 && w.week <= 18);
  const week = weeks.some((w) => w.week === askWeek) ? askWeek! : cur;
  const phase: MatchupView["phase"] = week < cur ? "final" : week === cur ? "live" : "ahead";

  const [matchups, stored, cards] = await Promise.all([
    getMatchups(leagueId, week),
    phase === "ahead" ? getSleeperProjections(season, week) : phase === "live" ? getProjections(season, week) : getWeekProjections(season, week),
    phase === "live" ? getCards(season, week) : Promise.resolve([]),
  ]);
  const rows = matchups ?? [];
  const proj = new Map<string, ProjectionRow>(stored.map((p) => [p.sleeper_id, p]));
  const teamName = (r: Roster | undefined) => users?.find((u) => u.user_id === r?.owner_id)?.display_name ?? (r ? `Team ${r.roster_id}` : "Unknown team");
  const rosterOf = (id: number) => rosters.find((r) => r.roster_id === id);

  const myRow = rows.find((m) => m.roster_id === mine.roster_id);
  let oppRow = myRow?.matchup_id != null ? rows.find((m) => m.matchup_id === myRow.matchup_id && m.roster_id !== mine.roster_id) : undefined;

  // Playoffs: Sleeper leaves matchup_id empty until the round is under way, but the bracket already has the pairing.
  let stage: string | null = null;
  let bracketNote: string | null = null;
  let bracketPairs: [number, number][] = [];
  if (phase !== "final" && myRow && !oppRow) {
    const [wb, lb] = await Promise.all([getBracket(leagueId, "winners"), getBracket(leagueId, "losers")]);
    const brackets: [BracketGame[], boolean][] = [[wb ?? [], true], [lb ?? [], false]];
    const open = (b: BracketGame[]) => b.filter((g) => g.w == null && typeof g.t1 === "number" && typeof g.t2 === "number");
    const id = mine.roster_id;
    for (const [b, winners] of brackets) {
      const game = open(b).find((g) => g.t1 === id || g.t2 === id);
      if (!game) continue;
      const label = stageName(game, b, winners);
      if (phase === "live") {
        oppRow = rows.find((m) => m.roster_id === (game.t1 === id ? game.t2 : game.t1));
        stage = label;
      } else {
        bracketNote = nextRound(game, b, winners, week, (rid) => teamName(rosterOf(rid)));
      }
      break;
    }
    if (phase === "live") bracketPairs = brackets.flatMap(([b]) => open(b).map((g) => [g.t1!, g.t2!] as [number, number]));
  }
  const oppRoster = oppRow ? rosterOf(oppRow.roster_id) : undefined;

  // names for anyone the projections don't cover (past weeks, players on bye, defenses)
  const shown = [myRow, oppRow].flatMap((m) => [...(m?.starters ?? []), ...(phase === "final" ? [] : (rosterOf(m?.roster_id ?? -1)?.players ?? []))]).map(String);
  const missing = [...new Set(shown)].filter((id) => id !== "0" && !proj.has(id));
  const info = new Map((await getPlayers(missing)).map((n) => [n.sleeper_id, n]));

  // kickoff per NFL team, from the cards (every carded player of a team shares it), to tell which games have started
  const kick = new Map<string, number>();
  for (const c of cards) {
    const team = proj.get(c.sleeper_id)?.team;
    if (team && c.kickoff && !kick.has(team)) kick.set(team, Date.parse(c.kickoff));
  }
  const now = Date.now();
  const remainingOf = (team: string | null): number => {
    if (phase === "final") return 0;
    const k = team ? kick.get(team) : undefined;
    if (phase === "ahead" || k == null || k > now) return 1;
    return Math.max(0, 1 - (now - k) / GAME_MS);
  };

  const toPlayer = (id: string): Player => {
    const pr = proj.get(id);
    const nm = info.get(id);
    const team = pr?.team ?? nm?.team ?? (DEF_RE.test(id) ? id : null);
    return {
      id,
      name: pr?.name ?? nm?.name ?? (DEF_RE.test(id) ? `${id} defense` : id),
      pos: pr?.position ?? nm?.position ?? (DEF_RE.test(id) ? "DEF" : "?"),
      team,
      opp: pr?.opponent ?? null,
      injury: pr?.injury_status ?? nm?.injury_status ?? null,
      proj: pr ? leaguePoints(pr.stats, league.scoring_settings) : 0,
      pStart: null, tier: null,
      started: remainingOf(team) < 1,
      rank: nm?.search_rank ?? null,
    };
  };

  const slots = startingSlots(league.roster_positions);
  const side = (row: MatchupRow, roster: Roster | undefined, lineup: (Player | null)[], isMe: boolean): Side => {
    const lines: Line[] = slots.map((slot, i) => {
      const player = lineup[i] ?? null;
      const remaining = player ? remainingOf(player.team) : 0;
      const scored = player && remaining < 1 ? (row.players_points?.[player.id] ?? 0) : null;
      return { slot, player, points: scored, remaining };
    });
    const soFar = lines.reduce((t, l) => t + (l.points ?? 0), 0);
    // expected finish: what's banked plus the unplayed share of each projection
    const total = phase === "final" ? (row.points ?? soFar)
      : lines.reduce((t, l) => t + (l.points ?? 0) + (l.player && available(l.player) ? l.player.proj * l.remaining : 0), 0);
    const s = roster?.settings;
    return {
      rosterId: row.roster_id, name: teamName(roster), isMe,
      record: s && (s.wins != null || s.losses != null) ? `${s.wins ?? 0}-${s.losses ?? 0}` : null,
      lines, total: Math.round(total * 100) / 100, soFar: Math.round(soFar * 100) / 100,
    };
  };
  const asSet = (row: MatchupRow) => slots.map((_, i) => {
    const id = String(row.starters?.[i] ?? "0");
    return id === "0" ? null : toPlayer(id);
  });
  const best = (row: MatchupRow, roster: Roster | undefined): (Player | null)[] => {
    const reserve = new Set((roster?.reserve ?? []).map(String));
    const active = (roster?.players ?? []).map(String).filter((id) => !reserve.has(id)).map(toPlayer);
    const set = asSet(row);
    const locked = new Map<number, Player>();
    set.forEach((p, i) => { if (p?.started) locked.set(i, p); });
    return bestLineup(slots, active, locked).lineup.map((s: Slot) => s.player);
  };
  const simPlayers = (s: Side): SimPlayer[] => s.lines.filter((l) => l.player).map((l) => ({
    pos: l.player!.pos, proj: available(l.player!) ? l.player!.proj : 0, soFar: l.points ?? 0, remaining: l.remaining,
  }));

  let me: Side | null = null, opp: Side | null = null, myBest: Side | null = null, sim: SimResult | null = null, simBest: SimResult | null = null;
  let note: string | null = null;
  if (!myRow) {
    note = phase === "ahead" ? `Sleeper has no week ${week} game for this league: its season ends before then.` : `Sleeper has no week ${week} matchup for your team.`;
  } else {
    // a later week has no lineups set yet, so both sides get their best lineup from today's rosters
    me = side(myRow, mine, phase === "ahead" ? best(myRow, mine) : asSet(myRow), true);
    if (!oppRow) {
      note = phase === "final" ? "You had no opponent that week (a bye, or your season was over)."
        : phase === "ahead"
          ? (bracketNote ?? `No week ${week} game for your team: its season in this league ends before then.`)
          : "No opponent this week: your team has a bye or its season is over.";
    } else {
      opp = side(oppRow, oppRoster, phase === "ahead" ? best(oppRow, oppRoster) : asSet(oppRow), false);
      if (phase !== "final" && stored.length > 0) {
        const seed = seedOf(`${leagueId}:${week}:${me.lines.map((l) => l.player?.id).join()}:${opp.lines.map((l) => l.player?.id).join()}`);
        sim = simulate(simPlayers(me), simPlayers(opp), 20000, seed);
        if (phase === "live") {
          const b = side(myRow, mine, best(myRow, mine), true);
          if (b.lines.some((l, i) => l.player?.id !== me!.lines[i].player?.id) && b.total > me.total + 0.05) {
            myBest = b;
            simBest = simulate(simPlayers(b), simPlayers(opp), 20000, seed);
          }
        }
      }
    }
  }

  // the rest of the league that week
  const seen = new Set<number>();
  const league_scores: Pairing[] = [];
  for (const m of rows) {
    if (seen.has(m.roster_id)) continue;
    const pair = bracketPairs.find((bp) => bp.includes(m.roster_id));
    const other = m.matchup_id != null ? rows.find((x) => x.matchup_id === m.matchup_id && x.roster_id !== m.roster_id)
      : pair ? rows.find((x) => x.roster_id === (pair[0] === m.roster_id ? pair[1] : pair[0])) : undefined;
    seen.add(m.roster_id);
    if (other) seen.add(other.roster_id);
    if (!other && m.matchup_id == null && phase !== "final") continue;
    league_scores.push({
      a: { name: teamName(rosterOf(m.roster_id)), points: m.points ?? 0 },
      b: other ? { name: teamName(rosterOf(other.roster_id)), points: other.points ?? 0 } : null,
      mine: m.roster_id === mine.roster_id || other?.roster_id === mine.roster_id,
    });
  }

  return { league, week, weeks, phase, me, opp, note, stage, sim, simBest, myBest, league_scores, hasProjections: stored.length > 0 };
}
