import Link from "next/link";
import { getUser } from "@/lib/data";
import { buildMatchup, type Line, type MatchupView, type Side } from "@/lib/matchup";
import type { SimResult } from "@/lib/simulate";
import { Problem, Tabs, slotLabel } from "../parts";

export const revalidate = 60;

export default async function MatchupPage({ params, searchParams }: {
  params: Promise<{ username: string; leagueId: string }>;
  searchParams: Promise<{ week?: string | string[] }>;
}) {
  const { username, leagueId } = await params;
  const { week } = await searchParams;
  const user = await getUser(decodeURIComponent(username));
  if (!user?.user_id) return <Problem text="That Sleeper account wasn't found." username={username} />;
  const ask = Number(Array.isArray(week) ? week[0] : week);
  const m = await buildMatchup(leagueId, user.user_id, Number.isInteger(ask) ? ask : undefined);
  if ("error" in m) return <Problem text={m.error} username={username} />;

  const base = `/u/${username}/${leagueId}`;
  const word = m.phase === "final" ? "Final" : m.phase === "live" ? "Projected" : "Projected, from today's rosters";

  return (
    <main>
      <Link href={`/u/${username}`} className="small">All leagues</Link>
      <h1 style={{ marginTop: 10 }}>{m.league.name.trim()}</h1>
      <p className="small" style={{ margin: "8px 0 0" }}>Week {m.week} matchup{m.me ? ` for ${m.me.name}` : ""}{m.stage ? `. ${m.stage}` : ""}</p>
      <Tabs base={base} active="matchup" />

      <nav className="chips" aria-label="Week">
        {m.weeks.map((w) => (
          <Link key={w.week} href={`${base}/matchup?week=${w.week}`} aria-current={w.week === m.week ? "true" : undefined}>
            {w.label} <span className="wk">week {w.week}</span>
          </Link>
        ))}
      </nav>

      {m.me && m.opp ? (
        <>
          <Versus me={m.me} opp={m.opp} word={word} phase={m.phase} />
          {m.sim && <Simulation m={m} sim={m.sim} />}
          {m.sim && <Moves m={m} sim={m.sim} base={base} />}
          {m.phase !== "final" && !m.hasProjections && (
            <p className="empty-state">Projections for week {m.week} aren&rsquo;t in yet, so there is nothing to simulate. They refresh every morning.</p>
          )}
          <h2>{m.phase === "final" ? "Starters" : m.phase === "live" ? "Lineups as set in Sleeper" : "Best lineups from today\u2019s rosters"}</h2>
          <Lineups me={m.me} opp={m.opp} phase={m.phase} />
        </>
      ) : (
        <p className="empty-state">{m.note}</p>
      )}

      {m.league_scores.length > 1 && (() => {
        const scored = m.phase === "final" || m.league_scores.some((p) => p.a.points > 0 || (p.b?.points ?? 0) > 0);
        return (
          <>
            <h2>Around the league</h2>
            <ul className="plain scores">
              {m.league_scores.map((p, i) => (
                <li key={i} className={p.mine ? "mine" : ""}>
                  <span>{p.a.name}{p.b ? <> <span className="small">vs</span> {p.b.name}</> : <span className="small"> (no opponent)</span>}</span>
                  {scored && <span className="pts">{p.a.points.toFixed(1)}{p.b ? ` \u2013 ${p.b.points.toFixed(1)}` : ""}</span>}
                </li>
              ))}
            </ul>
            {scored && m.phase !== "final" && <p className="small" style={{ marginTop: 10 }}>Points scored so far this week.</p>}
          </>
        );
      })()}

      <p className="foot">
        {m.phase === "final"
          ? "Scores are Sleeper\u2019s final points for that week."
          : "Projected totals are Sleeper\u2019s projections rescored with this league\u2019s settings, plus any points already scored. The simulation plays the week 20,000 times: each starter scores around his projection with the spread seen in past seasons (a 15-point receiver lands between about 5 and 25 four times in five). It treats players as independent, so it slightly understates swings from teammates in the same game, and kicker and defense spreads are estimates."}
      </p>
    </main>
  );
}

function Versus({ me, opp, word, phase }: { me: Side; opp: Side; word: string; phase: MatchupView["phase"] }) {
  const lead = me.total - opp.total;
  const verdict = phase === "final"
    ? (lead > 0 ? `You won by ${lead.toFixed(1)}` : lead < 0 ? `You lost by ${(-lead).toFixed(1)}` : "A tie")
    : (Math.abs(lead) < 0.05 ? "Dead even on projections" : lead > 0 ? `You're projected ahead by ${lead.toFixed(1)}` : `You're projected behind by ${(-lead).toFixed(1)}`);
  return (
    <section className="versus" aria-label={`${word} score`}>
      <TeamScore s={me} win={lead > 0} phase={phase} />
      <div className="vs" aria-hidden="true">vs</div>
      <TeamScore s={opp} win={lead < 0} phase={phase} />
      <p className={`verdict ${lead > 0 ? "up" : lead < 0 ? "down" : ""}`}>{verdict}{phase === "ahead" && <span className="small">from today&rsquo;s rosters</span>}</p>
    </section>
  );
}

function TeamScore({ s, win, phase }: { s: Side; win: boolean; phase: MatchupView["phase"] }) {
  return (
    <div className={`team ${win ? "ahead" : ""}`}>
      <div className="who">{s.name}{s.isMe && <span className="you">you</span>}</div>
      <div className="total">{s.total.toFixed(1)}</div>
      <div className="small">
        {s.record ? `${s.record} this season` : ""}{phase === "live" && s.soFar > 0 ? `${s.record ? ", " : ""}${s.soFar.toFixed(1)} scored so far` : ""}
        {s.carried > 0 ? ` (${s.carried.toFixed(1)} from the first week of this round)` : ""}
      </div>
    </div>
  );
}

function Simulation({ m, sim }: { m: MatchupView; sim: SimResult }) {
  const pct = Math.round(sim.winA * 100);
  return (
    <section className="simbox">
      <h2>Simulation</h2>
      <div className="odds">
        <div className="pct">{pct}%</div>
        <div>
          <div className="lead">chance you win{m.phase === "ahead" ? ", if both teams start their best lineup" : " with the lineups as they are set now"}</div>
          <div className="bar" role="img" aria-label={`You ${pct}%, ${m.opp!.name} ${100 - pct}%`}><span style={{ width: `${pct}%` }} /></div>
        </div>
      </div>
      <table className="board ranges">
        <thead>
          <tr><th scope="col">Team</th><th scope="col" className="num">Bad week</th><th scope="col" className="num">Typical</th><th scope="col" className="num">Good week</th></tr>
        </thead>
        <tbody>
          <tr><td>{m.me!.name}</td><td className="pts">{sim.a.p10.toFixed(0)}</td><td className="pts">{sim.a.median.toFixed(0)}</td><td className="pts">{sim.a.p90.toFixed(0)}</td></tr>
          <tr><td>{m.opp!.name}</td><td className="pts">{sim.b.p10.toFixed(0)}</td><td className="pts">{sim.b.median.toFixed(0)}</td><td className="pts">{sim.b.p90.toFixed(0)}</td></tr>
        </tbody>
      </table>
      <p className="small">A bad week is the score a team beats nine times in ten; a good week is one it reaches one time in ten.</p>
    </section>
  );
}

/** Bench swaps and free-agent adds, each with what it does to the projection and to the chance of winning. */
function Moves({ m, sim, base }: { m: MatchupView; sim: SimResult; base: string }) {
  const now = Math.round(sim.winA * 100);
  const bench = m.moves.filter((x) => x.kind === "bench");
  const adds = m.moves.filter((x) => x.kind === "add");
  // an add is measured against your best lineup, so that is the chance it has to beat
  const best = m.simBest ? Math.round(m.simBest.winA * 100) : now;
  const names = (ps: { name: string }[]) => ps.map((p) => p.name).join(", ");
  const chance = (from: number, to: number) => (to === from ? <>chance stays about <b>{to}%</b></> : <>chance {from}% to <b>{to}%</b></>);
  return (
    <section>
      <h2>Moves that help</h2>
      {m.moves.length === 0 ? (
        <p className="empty-state">
          {m.phase === "live" ? "Your lineup is already your best one, and no free agent would start for you this week." : "No free agent would start over anyone on your roster that week."}
        </p>
      ) : (
        <>
          {bench.length > 0 && (
            <>
              <h3 className="sub">From your bench</h3>
              <div className="pickups">
                {bench.map((x, i) => (
                  <article key={i} className="pick bench">
                    <div className="gain">+{x.gain.toFixed(1)}<small>pts</small></div>
                    <p><strong>Start {names(x.start)}</strong>{x.sit.length ? <>, sit {names(x.sit)}</> : null}.</p>
                    <p className="why">Win {chance(now, Math.round(x.win * 100))}.</p>
                  </article>
                ))}
              </div>
            </>
          )}
          {adds.length > 0 && (
            <>
              <h3 className="sub">From free agents</h3>
              <div className="pickups">
                {adds.map((x) => (
                  <article key={x.start[0].id} className="pick">
                    <div className="gain">+{x.gain.toFixed(1)}<small>pts</small></div>
                    <p>
                      <strong>Add {x.start[0].name}</strong> ({x.start[0].pos}{x.start[0].team ? `, ${x.start[0].team}` : ""}, {x.start[0].proj.toFixed(1)} projected)
                      {x.drop ? <>, drop {x.drop.name}</> : ", no drop needed"}.
                    </p>
                    {x.sit.length > 0 && x.sit[0].id !== x.drop?.id && <p className="why">Starts over {x.sit[0].name} ({x.sit[0].proj.toFixed(1)}).</p>}
                    <p className="why">Win {chance(best, Math.round(x.win * 100))}.</p>
                    {x.note && <p className="warn">{x.note}.</p>}
                  </article>
                ))}
              </div>
              <p className="small" style={{ marginTop: 12 }}>
                Each add is measured on its own against your best lineup{m.simBest ? ` (${best}% chance)` : ""}. Some of these players may still be on
                waivers. <Link href={`${base}/free-agents`}>See every free agent</Link>.
              </p>
            </>
          )}
        </>
      )}
    </section>
  );
}

function Cell({ l, phase }: { l: Line; phase: MatchupView["phase"] }) {
  if (!l.player) return <><td className="who empty-slot">Empty</td><td className="pts">{phase === "final" ? "0.0" : ""}</td></>;
  const p = l.player;
  const shown = phase === "final" ? (l.points ?? 0) : l.remaining < 1 ? (l.points ?? 0) : p.proj;
  return (
    <>
      <td className="who">
        <strong>{p.name}</strong>
        <span className="meta">
          {p.pos}{p.team ? `, ${p.team}` : ""}{p.opp && phase !== "final" ? ` vs ${p.opp}` : ""}
          {phase !== "final" && p.injury && <span className="tag">{p.injury}</span>}
          {phase === "live" && l.remaining < 1 && <span className="lock">{l.remaining <= 0 ? "final" : "playing"}{p.proj > 0 ? `, projected ${p.proj.toFixed(1)}` : ""}</span>}
        </span>
      </td>
      <td className="pts">{phase !== "final" && l.remaining >= 1 && p.proj === 0 ? "-" : shown.toFixed(1)}</td>
    </>
  );
}

function Lineups({ me, opp, phase }: { me: Side; opp: Side; phase: MatchupView["phase"] }) {
  return (
    <table className="board h2h">
      <thead>
        <tr>
          <th scope="col">Slot</th>
          <th scope="col">{me.name}</th>
          <th scope="col" className="num">{phase === "final" ? "Pts" : "Proj"}</th>
          <th scope="col">{opp.name}</th>
          <th scope="col" className="num">{phase === "final" ? "Pts" : "Proj"}</th>
        </tr>
      </thead>
      <tbody>
        {me.lines.map((l, i) => (
          <tr key={i}>
            <td className="slot">{slotLabel(l.slot)}</td>
            <Cell l={l} phase={phase} />
            <Cell l={opp.lines[i]} phase={phase} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}
