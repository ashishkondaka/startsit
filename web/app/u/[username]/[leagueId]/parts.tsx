import Link from "next/link";
import { injuryNote, type Player } from "@/lib/lineup";

/** The views of a league: this week's lineup plan, every free agent's projection, and the head-to-head matchup. */
export function Tabs({ base, active }: { base: string; active: "lineup" | "free-agents" | "matchup" }) {
  return (
    <nav className="tabs" aria-label="League views">
      <Link href={base} aria-current={active === "lineup" ? "page" : undefined}>Lineup</Link>
      <Link href={`${base}/free-agents`} aria-current={active === "free-agents" ? "page" : undefined}>Free agents</Link>
      <Link href={`${base}/matchup`} aria-current={active === "matchup" ? "page" : undefined}>Matchup</Link>
    </nav>
  );
}

export const slotLabel = (s: string) => (s === "SUPER_FLEX" ? "SFLX" : s === "WRRB_FLEX" ? "W/R" : s === "REC_FLEX" ? "W/T" : s);

export function ModelPill({ p }: { p: Player }) {
  if (p.pStart == null) {
    return <span className="pill none">{["QB", "RB", "WR", "TE"].includes(p.pos) ? "no call yet" : ""}</span>;
  }
  const pct = Math.round(p.pStart * 100);
  const cls = p.pStart >= 0.5 ? "start" : p.pStart >= 0.38 ? "lean" : "sit";
  // the number is the chance of a starter-level week, so the word describes that chance (not "sit 33%")
  const label = p.pStart >= 0.5 ? "Likely" : p.pStart >= 0.38 ? "Toss-up" : "Unlikely";
  return <span className={`pill ${cls}`} title={`${pct}% chance of a starter-level week`}>{label} {pct}%</span>;
}

export function Meta({ p }: { p: Player }) {
  return (
    <span className="meta">
      {p.pos}{p.team ? `, ${p.team}` : ""}{p.opp ? ` vs ${p.opp}` : p.proj === 0 ? ", no game or no projection" : ""}
      {(() => {
        const n = injuryNote(p);
        return n && <span className={n.warn ? "tag warn" : "tag"}>{n.text}</span>;
      })()}
      {p.started && <span className="lock">game started</span>}
    </span>
  );
}

export function Problem({ text, username }: { text: string; username: string }) {
  return (
    <main>
      <h1>Can&rsquo;t show this league</h1>
      <p className="error">{text}</p>
      <p><Link href={`/u/${username}`}>Back to your leagues</Link></p>
    </main>
  );
}
