// Playoff bracket wording. Pure functions, no I/O.
import type { BracketGame } from "./data";

const ordinal = (n: number) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th"}`;

/** What a bracket game is called: the title game, a placement game, a semifinal, or just a playoff round. */
export function stageName(g: BracketGame, bracket: BracketGame[], winners: boolean): string {
  if (!winners) return g.p ? `Consolation bracket, ${ordinal(g.p)}-place game` : "Consolation bracket";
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
