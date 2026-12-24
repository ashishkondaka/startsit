import Link from "next/link";
import { getUser } from "@/lib/data";
import { buildBoard, type Board } from "@/lib/board";
import { Meta, ModelPill, Problem, Tabs } from "../parts";

export const revalidate = 120;

const SHOWN = 40;
const PER_GROUP = 6;
const POSITION_NAME: Record<string, string> = { QB: "Quarterbacks", RB: "Running backs", WR: "Wide receivers", TE: "Tight ends", K: "Kickers", DEF: "Defenses" };

export default async function FreeAgentsPage({ params, searchParams }: {
  params: Promise<{ username: string; leagueId: string }>;
  searchParams: Promise<{ pos?: string | string[] }>;
}) {
  const { username, leagueId } = await params;
  const { pos } = await searchParams;
  const user = await getUser(decodeURIComponent(username));
  if (!user?.user_id) return <Problem text="That Sleeper account wasn't found." username={username} />;
  const board = await buildBoard(leagueId, user.user_id);
  if ("error" in board) return <Problem text={board.error} username={username} />;

  const base = `/u/${username}/${leagueId}`;
  const asked = String((Array.isArray(pos) ? pos[0] : pos) ?? "").toUpperCase();
  const filter = board.positions.includes(asked) ? asked : null;
  const pool = filter ? board.freeAgents.filter((f) => f.player.pos === filter) : board.freeAgents;
  const helps = pool.filter((f) => f.gain > 0).length;

  return (
    <main>
      <Link href={`/u/${username}`} className="small">All leagues</Link>
      <h1 style={{ marginTop: 10 }}>{board.league.name.trim()}</h1>
      <p className="small" style={{ margin: "8px 0 0" }}>Week {board.week} free agents for {board.teamName}</p>
      <Tabs base={base} active="free-agents" />

      <p className="key">
        Players nobody in this league has rostered, with this week&rsquo;s projection scored by this league&rsquo;s
        settings. <b>Lineup gain</b> is how many points a player would add to your best lineup this week; a dash
        means he wouldn&rsquo;t start for you. Players whose game has kicked off are left out.
      </p>

      <nav className="chips" aria-label="Position">
        <Link href={`${base}/free-agents`} aria-current={filter ? undefined : "true"}>All</Link>
        {board.positions.map((p) => (
          <Link key={p} href={`${base}/free-agents?pos=${p}`} aria-current={filter === p ? "true" : undefined}>{p}</Link>
        ))}
      </nav>

      {board.freeAgents.length === 0 || (filter && pool.length === 0) ? (
        <p className="empty-state">
          {board.hasProjections
            ? `No unrostered ${filter ?? "player"} has a projection this week.`
            : "Projections for this week aren't in yet. They refresh every morning."}
        </p>
      ) : filter ? (
        <>
          <FaTable rows={pool.slice(0, SHOWN)} />
          <p className="small" style={{ marginTop: 12 }}>
            {pool.length > SHOWN ? `Showing the top ${SHOWN} of ${pool.length} by projection.` : `${pool.length} ${pool.length === 1 ? "player" : "players"}.`}
            {helps > 0 ? ` Shaded rows would raise your lineup this week (${helps} in all).` : " None would raise your lineup this week."}
          </p>
        </>
      ) : (
        <>
          <p className="small" style={{ margin: "0 0 4px" }}>
            {helps > 0
              ? `Shaded rows would raise your lineup this week (${helps} free ${helps === 1 ? "agent" : "agents"} in all).`
              : "No free agent would raise your lineup this week."}
          </p>
          {board.positions.map((p) => {
            const group = board.freeAgents.filter((f) => f.player.pos === p);
            if (group.length === 0) return null;
            return (
              <section key={p}>
                <h2>{POSITION_NAME[p] ?? p}</h2>
                <FaTable rows={group.slice(0, PER_GROUP)} />
                {group.length > PER_GROUP && (
                  <p className="small" style={{ marginTop: 10 }}>
                    <Link href={`${base}/free-agents?pos=${p}`}>See the top {Math.min(SHOWN, group.length)} {p}</Link>
                  </p>
                )}
              </section>
            );
          })}
        </>
      )}

      <p className="foot">
        Points are Sleeper&rsquo;s weekly projections rescored with this league&rsquo;s settings, for this week only.
        The model&rsquo;s percentage is its chance that a player has a starter-level week (top 12 QB or TE, top 24 RB or
        WR). Some of these players may still be on waivers, and Sleeper will ask you to drop someone if your roster is full;
        the Lineup tab suggests who.
      </p>
    </main>
  );
}

function FaTable({ rows }: { rows: Board["freeAgents"] }) {
  return (
    <table className="board fa">
      <thead>
        <tr>
          <th scope="col" className="num">#</th>
          <th scope="col">Player</th>
          <th scope="col" className="num">Proj</th>
          <th scope="col" className="num">Lineup gain</th>
          <th scope="col" className="num model-h">Starter week?</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ player: p, gain }, i) => (
          <tr key={p.id} className={gain > 0 ? "changed" : ""}>
            <td className="rank">{i + 1}</td>
            <td className="who">
              <strong>{p.name}</strong><Meta p={p} /><span className="m-only"><ModelPill p={p} /></span>
            </td>
            <td className="pts">{p.proj.toFixed(1)}</td>
            <td className="gain">{gain > 0 ? `+${gain.toFixed(1)}` : <span aria-label="would not start">&ndash;</span>}</td>
            <td className="model"><ModelPill p={p} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
