"""Small Sleeper API client (public, read-only endpoints)."""
import functools, json, os, time, urllib.parse, urllib.request

import pandas as pd

API = os.environ.get("SLEEPER_API", "https://api.sleeper.app/v1")
PROJ_API = os.environ.get("SLEEPER_PROJ_API", "https://api.sleeper.com")
SKILL = ["QB", "RB", "WR", "TE"]
FANTASY_POS = ["QB", "RB", "WR", "TE", "K", "DEF"]


def get_json(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "startsit/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))


def nfl_state():
    return get_json(f"{API}/state/nfl")


def user(username):
    return get_json(f"{API}/user/{urllib.parse.quote(username)}")


def user_leagues(user_id, season):
    return get_json(f"{API}/user/{user_id}/leagues/nfl/{season}") or []


def league_rosters(league_id):
    return get_json(f"{API}/league/{league_id}/rosters") or []


def projections(season, week):
    """Weekly projections for every fantasy position: list of {player_id, stats, player, team, opponent}."""
    q = urllib.parse.urlencode([("season_type", "regular")] + [("position[]", p) for p in FANTASY_POS] + [("order_by", "pts_ppr")])
    return get_json(f"{PROJ_API}/projections/nfl/{season}/{week}?{q}") or []


@functools.lru_cache(maxsize=1)
def players():
    return get_json(f"{API}/players/nfl")


def injury_table():
    """Live injury designations from Sleeper, keyed by Sleeper player id."""
    rows = []
    for pid, p in players().items():
        if p.get("position") not in SKILL:
            continue
        prac = (p.get("practice_participation") or "").lower()
        prac = ("Did Not Participate In Practice" if ("dnp" in prac or "did not" in prac) else
                "Limited Participation in Practice" if ("limit" in prac or prac == "lp") else
                "Full Participation in Practice" if ("full" in prac or prac == "fp") else None)
        rows.append({"sleeper_id": str(pid), "report_status": p.get("injury_status"),
                     "report_primary_injury": p.get("injury_body_part"), "practice_status": prac,
                     "gsis_from_sleeper": (p.get("gsis_id") or "").strip() or None})
    return pd.DataFrame(rows)
