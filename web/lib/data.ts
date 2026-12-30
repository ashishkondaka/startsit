const SLEEPER = process.env.SLEEPER_API ?? "https://api.sleeper.app/v1";
const SB_URL = process.env.SUPABASE_URL ?? "";
const SB_KEY = process.env.SUPABASE_PUBLISHABLE_KEY ?? "";

async function sleeper<T>(path: string, revalidate = 300): Promise<T | null> {
  try {
    const r = await fetch(`${SLEEPER}${path}`, { next: { revalidate } });
    if (!r.ok) return null;
    const txt = await r.text();
    return txt ? (JSON.parse(txt) as T) : null;
  } catch {
    return null; // Sleeper unreachable: pages show a plain error instead of crashing
  }
}

export type SleeperUser = { user_id: string; username: string; display_name: string; avatar: string | null };
export type League = {
  league_id: string; name: string; season: string; total_rosters: number; status: string;
  roster_positions: string[]; scoring_settings: Record<string, number>; avatar: string | null;
  settings?: { playoff_week_start?: number; playoff_round_type?: number } | null;
};
export type Roster = { roster_id: number; owner_id: string | null; co_owners: string[] | null; players: string[] | null; starters: string[] | null; reserve: string[] | null; settings: { wins?: number; losses?: number } };

export const getState = () => sleeper<{ week: number; season: string; season_type: string; display_week: number }>("/state/nfl", 600);
export const getUser = (username: string) => sleeper<SleeperUser>(`/user/${encodeURIComponent(username)}`, 3600);
export const getLeagues = (userId: string, season: string) => sleeper<League[]>(`/user/${userId}/leagues/nfl/${season}`, 600);
export const getLeague = (leagueId: string) => sleeper<League>(`/league/${leagueId}`, 600);
export const getRosters = (leagueId: string) => sleeper<Roster[]>(`/league/${leagueId}/rosters`, 120);
export type MatchupRow = {
  roster_id: number; matchup_id: number | null; points: number | null;
  starters: string[] | null; starters_points: number[] | null; players: string[] | null; players_points: Record<string, number> | null;
};
/** Every team's lineup and points for a week. Sleeper refreshes points during games, so keep this short-lived. */
export const getMatchups = (leagueId: string, week: number) => sleeper<MatchupRow[]>(`/league/${leagueId}/matchups/${week}`, 60);

/** One game of a playoff bracket. t1/t2 are roster ids once known; *_from says which earlier game feeds the slot. */
export type BracketGame = {
  r: number; m: number; t1: number | null; t2: number | null; w: number | null; l: number | null; p?: number;
  t1_from?: { w?: number; l?: number } | null; t2_from?: { w?: number; l?: number } | null;
};
export const getBracket = (leagueId: string, which: "winners" | "losers") =>
  sleeper<BracketGame[]>(`/league/${leagueId}/${which}_bracket`, 300);

type SleeperProjection = {
  player_id: string; opponent: string | null; team: string | null; stats: Record<string, number> | null;
  player: { first_name?: string; last_name?: string; position?: string; team?: string | null; injury_status?: string | null } | null;
};
/**
 * Projections straight from Sleeper, for a week the database doesn't hold yet (the cloud job stores the
 * current week only). Same source and shape as getProjections.
 */
export async function getSleeperProjections(season: number, week: number): Promise<ProjectionRow[]> {
  const q = ["QB", "RB", "WR", "TE", "K", "DEF"].map((p) => `position[]=${p}`).join("&");
  try {
    const r = await fetch(`https://api.sleeper.com/projections/nfl/${season}/${week}?season_type=regular&${q}`, { next: { revalidate: 1800 } });
    if (!r.ok) return [];
    const rows = (await r.json()) as SleeperProjection[];
    return rows.filter((x) => (x.stats?.pts_ppr ?? 0) > 0).map((x) => ({
      sleeper_id: String(x.player_id),
      name: `${x.player?.first_name ?? ""} ${x.player?.last_name ?? ""}`.trim() || String(x.player_id),
      position: x.player?.position ?? "?",
      team: x.team ?? x.player?.team ?? null,
      opponent: x.opponent ?? null,
      injury_status: x.player?.injury_status ?? null,
      stats: x.stats ?? {},
    }));
  } catch {
    return [];
  }
}

export const getLeagueUsers = (leagueId: string) => sleeper<SleeperUser[]>(`/league/${leagueId}/users`, 3600);

async function sb<T>(path: string, init: RequestInit & { revalidate?: number } = {}): Promise<T[]> {
  if (!SB_URL || !SB_KEY) return [];
  const out: T[] = [];
  const page = 1000;
  for (let from = 0; ; from += page) {
    const r = await fetch(`${SB_URL}/rest/v1/${path}`, {
      ...init,
      headers: { apikey: SB_KEY, Authorization: `Bearer ${SB_KEY}`, Range: `${from}-${from + page - 1}`, ...(init.headers ?? {}) },
      next: { revalidate: init.revalidate ?? 120 },
    });
    if (!r.ok) throw new Error(`Supabase ${path.split("?")[0]}: ${r.status}`);
    const rows = (await r.json()) as T[];
    out.push(...rows);
    if (rows.length < page) return out;
  }
}

export type ProjectionRow = { sleeper_id: string; name: string; position: string; team: string | null; opponent: string | null; injury_status: string | null; stats: Record<string, number> };
export type PredictionRow = { sleeper_id: string; p_start: number; tier: number | null; predicted_at: string; state_hash: string };
export type CardRow = { sleeper_id: string; kickoff: string | null; state_hash: string; injury_final: boolean | null };
export type PlayerRow = { sleeper_id: string; name: string; position: string | null; team: string | null; injury_status: string | null; search_rank: number | null };

export const getProjections = (season: number, week: number) =>
  sb<ProjectionRow>(`projections?select=sleeper_id,name,position,team,opponent,injury_status,stats&season=eq.${season}&week=eq.${week}&pts_ppr=gt.0`);
export const getPredictions = (season: number, week: number) =>
  sb<PredictionRow>(`predictions?select=sleeper_id,p_start,tier,predicted_at,state_hash&season=eq.${season}&week=eq.${week}`, { revalidate: 60 });
/** Any week's stored projections (names and positions too), including players projected for nothing. */
export const getWeekProjections = (season: number, week: number) =>
  sb<ProjectionRow>(`projections?select=sleeper_id,name,position,team,opponent,injury_status,stats&season=eq.${season}&week=eq.${week}`, { revalidate: 600 });
export const getCards = (season: number, week: number) =>
  sb<CardRow>(`cards?select=sleeper_id,kickoff,state_hash,injury_final&season=eq.${season}&week=eq.${week}`);
export const getPlayers = (ids: string[]) =>
  ids.length ? sb<PlayerRow>(`players?select=sleeper_id,name,position,team,injury_status,search_rank&sleeper_id=in.(${ids.map(encodeURIComponent).join(",")})`, { revalidate: 3600 }) : Promise.resolve([]);
export const getRanks = () =>
  sb<{ sleeper_id: string; search_rank: number | null }>(`players?select=sleeper_id,search_rank&search_rank=not.is.null&search_rank=lt.1000`, { revalidate: 3600 });

export async function getStatus() {
  const [worker, runs] = await Promise.all([
    sb<{ worker: string; model: string; last_seen: string; message: string | null }>(`worker_status?select=worker,model,last_seen,message&order=last_seen.desc&limit=1`, { revalidate: 60 }),
    sb<{ finished_at: string; ok: boolean; week: number }>(`job_runs?select=finished_at,ok,week&ok=eq.true&order=finished_at.desc&limit=1`, { revalidate: 60 }),
  ]).catch(() => [[], []] as const);
  // how the model did on the most recent finished week (pipeline/grade.py); empty until a week has been graded
  const grades = await sb<{ week: number; players: number; model_correct: number; proj_correct: number }>(
    `week_grades?select=week,players,model_correct,proj_correct&order=season.desc,week.desc&limit=1`, { revalidate: 600 }).catch(() => []);
  return { worker: worker[0] ?? null, lastRun: runs[0] ?? null, grade: grades[0] ?? null };
}

/** Register a username so the weekly job includes its leagues' players. Best effort. */
export async function trackUser(username: string, userId: string) {
  if (!SB_URL || !SB_KEY) return;
  await fetch(`${SB_URL}/rest/v1/rpc/track_user`, {
    method: "POST",
    headers: { apikey: SB_KEY, Authorization: `Bearer ${SB_KEY}`, "Content-Type": "application/json" },
    body: JSON.stringify({ p_username: username.toLowerCase(), p_user_id: userId }),
    cache: "no-store",
  }).catch(() => undefined);
}
