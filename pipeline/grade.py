"""Grade the model on finished weeks: were its start/sit calls right?

For each finished week that has predictions and no grade yet:
  truth       a player was a starter if he finished top 12 (QB, TE) or top 24 (RB, WR) in PPR at his position
  model       calls START for its top 12 / 24 by P(START) at each position, among the players it scored
  projections calls START for the top 12 / 24 by Sleeper's projected PPR, among the same players
Every method makes the same number of START calls, so the two accuracies compare fairly. This is the same
"ranked accuracy" used to test the model before it went live (local/compare.py).

The per-player rows are written once and never changed, so later rescoring or retraining can't rewrite history.
"""
from datetime import datetime, timezone

import pandas as pd
import nflreadpy as nfl

CUT = {"QB": 12, "RB": 24, "WR": 24, "TE": 12}


def week_is_final(sched, stats, season, week):
    """True when every game has a final score and nflverse has player stats for every team that played."""
    s = sched[(sched.season == season) & (sched.week == week) & (sched.game_type == "REG")]
    if s.empty or s.home_score.isna().any():
        return False
    teams = set(s.home_team) | set(s.away_team)
    have = set(stats[(stats.season == season) & (stats.week == week) & (stats.season_type == "REG")].team.replace({"OAK": "LV"}))
    return teams <= have


def grade(calls, stats, season, week):
    """calls: DataFrame with sleeper_id, gsis_id, position, p_start, model, proj_ppr (one row per scored player).
    Returns (per-player DataFrame, summary dict)."""
    st = stats[(stats.season == season) & (stats.week == week) & (stats.season_type == "REG") & stats.position.isin(CUT)].copy()
    st["ppr"] = st.fantasy_points_ppr.fillna(0)
    st["pos_rank"] = st.groupby("position").ppr.rank(ascending=False, method="first")  # as in training (local/build.py)
    st = st.rename(columns={"player_id": "gsis_id"})[["gsis_id", "ppr", "pos_rank"]]

    d = calls[calls.position.isin(CUT)].merge(st, on="gsis_id", how="left")
    d["played"] = d.ppr.notna()
    d["was_starter"] = d.played & (d.pos_rank <= d.position.map(CUT))
    d["proj_ppr"] = d.proj_ppr.fillna(0)
    cut = d.position.map(CUT)
    d["model_call"] = d.groupby("position").p_start.rank(ascending=False, method="first") <= cut
    d["proj_call"] = d.groupby("position").proj_ppr.rank(ascending=False, method="first") <= cut
    summary = {
        "season": season, "week": week, "players": int(len(d)), "starters": int(d.was_starter.sum()),
        "model_correct": int((d.model_call == d.was_starter).sum()),
        "proj_correct": int((d.proj_call == d.was_starter).sum()),
        "model": d.model.mode().iat[0] if len(d) else None,
        "graded_at": datetime.now(timezone.utc).isoformat(),
    }
    return d, summary


def run(db, season, current_week, log=print):
    """Grade every finished week before current_week that has predictions and no grade yet."""
    done = {r["week"] for r in db.select("week_grades", f"?select=week&season=eq.{season}")}
    todo = [w for w in range(1, current_week) if w not in done]
    if not todo:
        return
    stats = sched = None
    for week in todo:
        preds = db.select("predictions", f"?select=sleeper_id,p_start,model&season=eq.{season}&week=eq.{week}")
        if not preds:
            continue
        if stats is None:
            stats = nfl.load_player_stats([season]).to_pandas()
            sched = nfl.load_schedules([season]).to_pandas()
            for c in ("home_team", "away_team"):
                sched[c] = sched[c].replace({"OAK": "LV"})
        if not week_is_final(sched, stats, season, week):
            log(f"grading: week {week} results aren't all in yet; will retry on the next run")
            continue
        cards = pd.DataFrame(db.select("cards", f"?select=sleeper_id,gsis_id,position&season=eq.{season}&week=eq.{week}"))
        proj = pd.DataFrame(db.select("projections", f"?select=sleeper_id,pts_ppr&season=eq.{season}&week=eq.{week}"),
                            columns=["sleeper_id", "pts_ppr"]).rename(columns={"pts_ppr": "proj_ppr"})
        calls = pd.DataFrame(preds).merge(cards, on="sleeper_id").merge(proj, on="sleeper_id", how="left")
        d, summary = grade(calls, stats, season, week)
        if summary["players"] < 50:
            log(f"grading: week {week} has only {summary['players']} scored players; skipped")
            continue
        rows = [{"season": season, "week": week, "sleeper_id": x.sleeper_id, "position": x.position, "model": x.model,
                 "p_start": float(x.p_start), "proj_ppr": float(x.proj_ppr),
                 "actual_ppr": float(x.ppr) if x.played else None,
                 "pos_rank": int(x.pos_rank) if x.played else None, "was_starter": bool(x.was_starter),
                 "model_call": bool(x.model_call), "proj_call": bool(x.proj_call)} for x in d.itertuples()]
        db.upsert("graded_calls", rows, "season,week,sleeper_id")
        db.upsert("week_grades", [summary], "season,week")
        n = summary["players"]
        log(f"graded week {week}: model {summary['model_correct']}/{n}, projections {summary['proj_correct']}/{n}")
