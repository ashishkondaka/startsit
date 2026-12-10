import Link from "next/link";
import { getUser } from "@/lib/data";
import { buildBoard, type Board } from "@/lib/board";
import { injuryNote, type Pickup, type Player, type Slot } from "@/lib/lineup";

export const revalidate = 120;

export default async function LeaguePage({ params }: { params: Promise<{ username: string; leagueId: string }> }) {
  const { username, leagueId } = await params;
  const user = await getUser(decodeURIComponent(username));
  if (!user?.user_id) return <Problem text="That Sleeper account wasn't found." username={username} />;
  const board = await buildBoard(leagueId, user.user_id);
  if ("error" in board) return <Problem text={board.error} username={username} />;

  const gain = Math.round((board.bestTotal - board.currentTotal) * 10) / 10;
  const changed = new Set(board.moves.start.map((p) => p.id));
  const { start, sit } = board.moves;

  return (
    <main>
      <Link href={`/u/${username}`} className="small">All leagues</Link>
      <h1 style={{ marginTop: 10 }}>{board.league.name.trim()}</h1>
      <p className="small" style={{ margin: "8px 0 0" }}>Week {board.week} plan for {board.teamName}</p>

      <div className="score">
        <div className="total" aria-label={`Projected ${board.bestTotal.toFixed(1)} points`}>{board.bestTotal.toFixed(1)}</div>
        <div className="note">
          <div className="small">projected points with the best lineup</div>
          {gain > 0.05 ? (
            <div className="delta">+{gain.toFixed(1)} over your lineup in Sleeper now</div>
          ) : (
            <div className="delta" style={{ color: "var(--ink)" }}>Your Sleeper lineup is already the best one</div>
          )}
          <ModelStatus board={board} />
        </div>
      </div>

      {start.length > 0 ? (
        <div className="moves" role="status">
          <b>Start</b> {names(start)}. <b>Sit</b> {sit.length ? names(sit) : "an empty slot"}.
          {start.some((p) => p.injury === "Questionable") && (
            <> {names(start.filter((p) => p.injury === "Questionable"))} {start.filter((p) => p.injury === "Questionable").length > 1 ? "are" : "is"} questionable,
              so check the final injury report before kickoff.</>
          )}
        </div>
      ) : (
        <div className="moves none">No lineup changes needed this week.</div>
      )}

      <h2>Lineup</h2>
      <p className="key">
        The percentage is the model&rsquo;s chance that a player has a starter-level week (top 12 QB or TE, top 24 RB
        or WR). 33% means he probably won&rsquo;t; 60% means he probably will.
      </p>
      {board.status.grade && board.status.grade.players > 0 && (
        <p className="key">
          Week {board.status.grade.week} check: the model got {pctOf(board.status.grade.model_correct, board.status.grade.players)}%
          of its start/sit calls right across {board.status.grade.players} players; Sleeper&rsquo;s projections alone
          got {pctOf(board.status.grade.proj_correct, board.status.grade.players)}%.
        </p>
      )}
      <LineupTable slots={board.best} changed={changed} />

      <h2>Pickups</h2>
      {board.pickups.length === 0 ? (
        <p className="empty-state">
          {board.hasProjections
            ? "No free agent raises your projected lineup this week. Check back after injury news."
            : "Projections for this week aren't in yet. They refresh every morning."}
        </p>
      ) : (
        <>
          <div className="pickups">{board.pickups.map((p) => <PickCard key={p.add.id} p={p} />)}</div>
          {board.alsoConsider.length > 0 && (
            <p className="alt">
              Also worth a look: {board.alsoConsider.map((p, i) => (
                <span key={p.add.id}>{i > 0 && ", "}{p.add.name} ({p.add.pos}, +{p.gain.toFixed(1)})</span>
              ))}.
            </p>
          )}
        </>
      )}

      <div className={board.reserve.length > 0 ? "cols" : ""}>
        <section>
          <h2>Bench</h2>
          <PlainList players={board.bench} />
        </section>
        {board.reserve.length > 0 && (
          <section>
            <h2>Injured reserve</h2>
            <PlainList players={board.reserve} />
          </section>
        )}
      </div>

      <p className="foot">
        Points are Sleeper&rsquo;s weekly projections rescored with this league&rsquo;s settings. The model&rsquo;s percentage
        comes from a model trained on results since 2019; it doesn&rsquo;t change the lineup, it tells you how
        confident to be. Pickups look at this week only, so
        check a player&rsquo;s role before dropping anyone, and some free agents may still be on waivers.
      </p>
    </main>
  );
}

function names(ps: Player[]) {
  return ps.map((p) => p.name).join(", ");
}

function ModelStatus({ board }: { board: Board }) {
  const w = board.status.worker;
  const mins = w ? Math.round((Date.now() - Date.parse(w.last_seen)) / 60000) : null;
  // the laptop worker checks in at least every 2 hours
  const online = mins != null && mins <= 150 && !(w?.message ?? "").startsWith("waiting");
  const { scored, eligible } = board.modelCoverage;
  return (
    <div className="status">
      <span className={`dot ${online ? "on" : "off"}`} aria-hidden="true" />
      <span>
        Model calls for {scored} of {eligible} players
        {online ? "; model online" : w ? `; model last online ${ago(mins!)}` : "; model hasn't connected yet"}
      </span>
    </div>
  );
}

function pctOf(n: number, total: number) {
  return Math.round((100 * n) / total);
}

function ago(mins: number) {
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
}

function ModelPill({ p }: { p: Player }) {
  if (p.pStart == null) {
    return <span className="pill none">{["QB", "RB", "WR", "TE"].includes(p.pos) ? "no call yet" : ""}</span>;
  }
  const pct = Math.round(p.pStart * 100);
  const cls = p.pStart >= 0.5 ? "start" : p.pStart >= 0.38 ? "lean" : "sit";
  // the number is the chance of a starter-level week, so the word describes that chance (not "sit 33%")
  const label = p.pStart >= 0.5 ? "Likely" : p.pStart >= 0.38 ? "Toss-up" : "Unlikely";
  return <span className={`pill ${cls}`} title={`${pct}% chance of a starter-level week`}>{label} {pct}%</span>;
}

function Meta({ p }: { p: Player }) {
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

function LineupTable({ slots, changed }: { slots: Slot[]; changed: Set<string> }) {
  return (
    <table className="board">
      <thead>
        <tr>
          <th scope="col">Slot</th>
          <th scope="col">Player</th>
          <th scope="col" className="num">Proj</th>
          <th scope="col" className="num model-h">Starter week?</th>
        </tr>
      </thead>
      <tbody>
        {slots.map((s) => (
          <tr key={s.index} className={s.player ? (changed.has(s.player.id) ? "changed" : "") : "empty"}>
            <td className="slot">{s.slot === "SUPER_FLEX" ? "SFLX" : s.slot === "WRRB_FLEX" ? "W/R" : s.slot === "REC_FLEX" ? "W/T" : s.slot}</td>
            <td className="who">
              {s.player ? (<><strong>{s.player.name}</strong><Meta p={s.player} /><span className="m-only"><ModelPill p={s.player} /></span></>) : "Nobody available"}
            </td>
            <td className="pts">{s.player ? s.player.proj.toFixed(1) : ""}</td>
            <td className="model">{s.player && <ModelPill p={s.player} />}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function PickCard({ p }: { p: Pickup }) {
  return (
    <article className="pick">
      <div className="gain">+{p.gain.toFixed(1)}<small>pts</small></div>
      <p>
        <strong>Add {p.add.name}</strong> ({p.add.pos}{p.add.team ? `, ${p.add.team}` : ""}, {p.add.proj.toFixed(1)} projected)
        {p.drop ? <>, drop {p.drop.name} ({p.drop.proj.toFixed(1)})</> : ", no drop needed"}.
      </p>
      {p.replaces && p.replaces.id !== p.drop?.id && <p className="why">Starts over {p.replaces.name} ({p.replaces.proj.toFixed(1)}).</p>}
      {(p.modelNote || p.add.pStart != null) && (
        <p className="why">{p.modelNote ?? "Model"}{p.add.pStart != null ? `: ${Math.round(p.add.pStart * 100)}% chance of a starter-level week` : ""}.</p>
      )}
      {p.dropNote && <p className="warn">{p.dropNote}.</p>}
    </article>
  );
}

function PlainList({ players }: { players: Player[] }) {
  if (!players.length) return <p className="small">Nobody here.</p>;
  return (
    <ul className="plain">
      {players.map((p) => (
        <li key={p.id}>
          <span><strong>{p.name}</strong><Meta p={p} /></span>
          <span style={{ textAlign: "right" }}>
            <span className="pts" style={{ font: "700 20px var(--display)" }}>{p.proj > 0 ? p.proj.toFixed(1) : "-"}</span>
            <br /><ModelPill p={p} />
          </span>
        </li>
      ))}
    </ul>
  );
}

function Problem({ text, username }: { text: string; username: string }) {
  return (
    <main>
      <h1>Can&rsquo;t show this league</h1>
      <p className="error">{text}</p>
      <p><Link href={`/u/${username}`}>Back to your leagues</Link></p>
    </main>
  );
}
