import Link from "next/link";
import { redirect } from "next/navigation";
import { getLeagues, getState, getUser, trackUser } from "@/lib/data";

export default async function UserPage({ params }: { params: Promise<{ username: string }> }) {
  const { username } = await params;
  const user = await getUser(decodeURIComponent(username));
  if (!user?.user_id) {
    return (
      <main>
        <h1>No Sleeper account named &ldquo;{decodeURIComponent(username)}&rdquo;</h1>
        <p className="error">Check the spelling in the Sleeper app under Profile, then <Link href="/">try again</Link>.</p>
      </main>
    );
  }
  const state = await getState();
  const season = state?.season ?? String(new Date().getFullYear());
  const leagues = ((await getLeagues(user.user_id, season)) ?? []).filter((l) => l.status !== "pre_draft");
  await trackUser(user.username || username, user.user_id);

  if (leagues.length === 1) redirect(`/u/${encodeURIComponent(username)}/${leagues[0].league_id}`);

  return (
    <main>
      <h1>{user.display_name}</h1>
      {leagues.length === 0 ? (
        <p className="error">No {season} leagues on this account yet. Recommendations appear once a league has drafted.</p>
      ) : (
        <>
          <p className="small">Choose a league for this week&rsquo;s lineup and pickups.</p>
          <ul className="leagues">
            {leagues.map((l) => (
              <li key={l.league_id}>
                <Link href={`/u/${encodeURIComponent(username)}/${l.league_id}`}>
                  <strong>{l.name.trim()}</strong>
                  <span className="small">{l.total_rosters} teams, {scoringLabel(l.scoring_settings)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}

function scoringLabel(s: Record<string, number>) {
  const rec = s.rec ?? 0;
  return rec >= 1 ? "PPR" : rec >= 0.5 ? "half-PPR" : rec > 0 ? `${rec} per catch` : "standard";
}
