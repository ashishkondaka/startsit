// Playoff bracket wording. Pure functions, no I/O.
import type { BracketGame } from "./data";

const ordinal = (n: number) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th"}`;

/** What a bracket game is called: the title game, a placement game, a semifinal, or just a playoff round. */
export function stageName(g: BracketGame, bracket: BracketGame[], winners: boolean): string {
  if (!winners) return g.p === 1 ? "Consolation bracket final" : g.p ? `Consolation bracket, ${ordinal(g.p)}-place game` : "Consolation bracket";
  if (g.p === 1) return "Championship";
  if (g.p) return `${ordinal(g.p)}-place game`;
  const feedsFinal = bracket.some((x) => x.p === 1 && (x.t1_from?.w === g.m || x.t2_from?.w === g.m));
  return feedsFinal ? "Semifinal" : `Playoffs, round ${g.r}`;
}

/** Next week's game isn't set until this week's is decided: say who is waiting on each result. */
export function nextRound(g: BracketGame, bracket: BracketGame[], winners: boolean, week: number, name: (rosterId: number) => string): string {
  const describe = (key: "w" | "l"): string | null => {
    const next = bracket.find((x) => x.t1_from?.[key] === g.m || x.t2_from?.[key] === g.m);
    if (!next) return null;
    const mineIsT1 = next.t1_from?.[key] === g.m;
    const team = mineIsT1 ? next.t2 : next.t1;
    const from = mineIsT1 ? next.t2_from : next.t1_from;
    let who = "an opponent still to be decided";
    if (typeof team === "number") who = name(team);
    else if (from) {
      const src = bracket.find((x) => x.m === (from.w ?? from.l));
      if (src && typeof src.t1 === "number" && typeof src.t2 === "number") who = `the ${from.w != null ? "winner" : "loser"} of ${name(src.t1)} vs ${name(src.t2)}`;
    }
    return `you play ${who} in the ${stageName(next, bracket, winners).replace(/^Championship$/, "championship").replace(/^Semifinal$/, "semifinal")}`;
  };
  const win = describe("w");
  const lose = describe("l");
  if (!win && !lose) return `No week ${week} game: this week is your last of the season in this league.`;
  return `Week ${week} depends on this week's result. ${win ? `Win and ${win}` : "Win and your season is over"}; ${lose ? `lose and ${lose}` : "lose and your season is over"}.`
    + " The simulation appears here once Sleeper sets the pairing.";
}

/**
 * Which NFL weeks a playoff round is played in. Sleeper's playoff_round_type: 0 = one week per round,
 * 1 = one week per round with a two-week championship, 2 = two weeks per round.
 */
export function weeksOfRound(round: number, start: number, type: number, lastRound: number): number[] {
  if (type === 2) return [start + 2 * (round - 1), start + 2 * (round - 1) + 1];
  const first = start + round - 1;
  return type === 1 && round === lastRound ? [first, first + 1] : [first];
}

export function roundOfWeek(week: number, start: number, type: number, lastRound: number): number | null {
  for (let r = 1; r <= lastRound; r++) if (weeksOfRound(r, start, type, lastRound).includes(week)) return r;
  return null;
}

export type ResolvedGame = { game: BracketGame; t1: number | null; t2: number | null; provisional: boolean };

/**
 * Who plays in each game of a round. Sleeper fills in a game's teams only once the games feeding it are
 * official, which can be a day or two after they were played. `decide` supplies the result of a finished game
 * Sleeper hasn't recorded yet (from that week's points); games resolved that way are marked provisional.
 */
export function resolveRound(
  bracket: BracketGame[], round: number,
  decide: (g: BracketGame, t1: number, t2: number) => { w: number; l: number } | null,
): ResolvedGame[] {
  const byId = new Map(bracket.map((g) => [g.m, g]));
  const teams = (g: BracketGame, depth = 0): ResolvedGame => {
    let provisional = false;
    const slot = (team: number | null, from: BracketGame["t1_from"]): number | null => {
      if (typeof team === "number") return team;
      const src = from ? byId.get((from.w ?? from.l)!) : undefined;
      if (!src || depth > 6) return null;
      let res: { w: number; l: number } | null = src.w != null && src.l != null ? { w: src.w, l: src.l } : null;
      if (!res) {
        const s = teams(src, depth + 1);
        res = s.t1 != null && s.t2 != null ? decide(src, s.t1, s.t2) : null;
        if (res) provisional = true;
      }
      return res ? (from!.w != null ? res.w : res.l) : null;
    };
    const t1 = slot(g.t1, g.t1_from);
    const t2 = slot(g.t2, g.t2_from);
    return { game: g, t1, t2, provisional };
  };
  return bracket.filter((g) => g.r === round).map((g) => teams(g));
}
