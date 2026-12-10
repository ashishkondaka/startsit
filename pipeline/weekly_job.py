"""Cloud job (GitHub Actions): refresh this week's projections and player cards in Supabase.

Steps
  1. Work out the NFL week to plan for.
  2. Save Sleeper's projections for every fantasy position (used for lineups and free-agent pickups).
  3. Collect players that need a model call: everyone rostered in a tracked user's leagues,
     the top projected players at each position (likely free-agent pickups), and every
     fantasy-relevant player by recent form.
  4. Build model-ready cards and upsert them. Changed cards (new injury news, etc.) go back to
     "pending" so the laptop worker re-scores them.

Env: SUPABASE_URL, SUPABASE_SECRET_KEY. Optional: SEASON, WEEK (override), DRY_RUN=1.
"""
import os, sys, traceback
from datetime import datetime, timezone

import db
import grade
import sleeper
import market
from cards import build_week_cards, card_state, current_week, load_schedule, practice_day, state_hash, week_games

TOP_PROJECTED = {"QB": 40, "RB": 90, "WR": 120, "TE": 50}
DRY = os.environ.get("DRY_RUN") == "1"


def log(msg):
    print(f"[{datetime.now(timezone.utc):%H:%M:%S}] {msg}", flush=True)


def target_week():
    if os.environ.get("SEASON") and os.environ.get("WEEK"):
        return int(os.environ["SEASON"]), int(os.environ["WEEK"])
    st = sleeper.nfl_state()
    if st.get("season_type") != "regular":
        return None, None
    season = int(st["season"])
    week = int(st.get("week") or st.get("display_week") or 1)
    # Sleeper can lag a day after Monday night; nflverse knows when a week's games are all final.
    try:
        week = max(week, current_week(load_schedule(season), season))
    except Exception as e:
        log(f"schedule check skipped: {e}")
    return season, week


def projection_rows(season, week):
    rows = []
    for p in sleeper.projections(season, week):
        pl, stats = p.get("player") or {}, p.get("stats") or {}
        pos = pl.get("position")
        if pos not in sleeper.FANTASY_POS or not stats:
            continue
        name = " ".join(x for x in [pl.get("first_name"), pl.get("last_name")] if x) or p.get("team")
        rows.append({
            "season": season, "week": week, "sleeper_id": str(p["player_id"]), "name": name, "position": pos,
            "team": p.get("team") or pl.get("team"), "opponent": p.get("opponent"),
            "injury_status": pl.get("injury_status"), "stats": stats,
            "pts_ppr": stats.get("pts_ppr"), "pts_half_ppr": stats.get("pts_half_ppr"), "pts_std": stats.get("pts_std"),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
    return rows


def player_rows():
    rows = []
    for pid, p in sleeper.players().items():
        pos = p.get("position")
        if pos not in sleeper.FANTASY_POS or (pos != "DEF" and not p.get("team") and not p.get("active")):
            continue
        name = p.get("full_name") or " ".join(x for x in [p.get("first_name"), p.get("last_name")] if x) or pid
        rows.append({"sleeper_id": str(pid), "name": name, "position": pos, "team": p.get("team"),
                     "injury_status": p.get("injury_status"), "search_rank": p.get("search_rank"),
                     "updated_at": datetime.now(timezone.utc).isoformat()})
    return rows


def wanted_players(season, proj_rows):
    ids, seen_leagues = set(), set()
    users = [] if DRY else db.select("tracked_users", "?select=username,sleeper_user_id")
    for u in users:
        for lg in sleeper.user_leagues(u["sleeper_user_id"], season):
            if lg["league_id"] in seen_leagues:
                continue
            seen_leagues.add(lg["league_id"])
            for r in sleeper.league_rosters(lg["league_id"]):
                ids.update(str(x) for x in (r.get("players") or []))
    for pos, n in TOP_PROJECTED.items():
        top = sorted((r for r in proj_rows if r["position"] == pos), key=lambda r: -(r["pts_ppr"] or 0))[:n]
        ids.update(r["sleeper_id"] for r in top)
    log(f"{len(users)} tracked users, {len(seen_leagues)} leagues, {len(ids)} players wanted")
    return ids


NEW_CARD_COLUMNS = ("state_v4", "injury_source", "injury_final")


def practice_history(cards, season, week, sched, now=None):
    """Each card's practice days so far this week, for the v4 card.

    NFL.com's page only shows a club's newest practice report, so every run saves that day's level to the
    practice_log table (once the day's report is out; see cards.practice_day) and reads the week back.
    Without the table, each card gets just today's level.
    """
    games = week_games(sched, season, week)
    today = practice_day(games, now)
    rows = [{"season": season, "week": week, "gsis_id": x.gsis_id, "team": x.team, "day": today[x.team],
             "status": DAY_CODE.get(x.practice_status, x.practice_status)}
            for x in cards.itertuples() if x.team in today and isinstance(x.practice_status, str) and x.practice_status.strip()]
    hist = {}
    try:
        if rows and not DRY:
            db.upsert("practice_log", rows, "season,week,gsis_id,day")
        for r in db.select("practice_log", f"?season=eq.{season}&week=eq.{week}&select=gsis_id,day,status&order=day.asc"):
            hist.setdefault(r["gsis_id"], []).append({"date": r["day"], "status": r["status"]})
    except Exception as e:
        log(f"practice log unavailable ({str(e)[:120]}); v4 cards get today's practice only")
        for r in rows:
            hist.setdefault(r["gsis_id"], []).append({"date": r["day"], "status": r["status"]})
    return [hist.get(g) for g in cards.gsis_id]


DAY_CODE = {"Full Participation in Practice": "FULL", "Limited Participation in Practice": "LIMITED",
            "Did Not Participate In Practice": "DIDNOT", "Did Not Participate in Practice": "DIDNOT"}


def main():
    started = datetime.now(timezone.utc)
    season = week = None
    run = {"kind": "weekly", "started_at": started.isoformat()}
    try:
        season, week = target_week()
        if season is None:
            log("Not the regular season; nothing to do.")
            return
        log(f"planning for {season} week {week}")
        proj = projection_rows(season, week)
        log(f"projections: {len(proj)} players")
        players = player_rows()
        log(f"players: {len(players)} fantasy-position players")
        ids = wanted_players(season, proj)
        cards = build_week_cards(season, week, ids, include_relevant=True, log=log)
        # v3 cards also carry outside opinions (Sleeper and ESPN projections, FantasyPros consensus). Both card
        # texts are stored: the laptop worker sends whichever one its model was trained on.
        try:
            cards = market.add_live(cards, season, week, proj, load_schedule(season), log=log)
            cards["state_v3"] = [card_state(x) for _, x in cards.iterrows()]
        except Exception as e:
            log(f"outside opinions skipped: {e}")
            cards["state_v3"] = None
        # v4 cards: the v3 card with every practice day so far and whether the club's final report is out
        cards["practice_days"] = practice_history(cards, season, week, load_schedule(season))
        cards["state_v4"] = [card_state(x, practice=True) if isinstance(x.state_v3, str) else None for _, x in cards.iterrows()]
        cards["state_hash"] = [state_hash(a, b, c) for a, b, c in zip(cards.state, cards.state_v3, cards.state_v4)]
        card_rows = [{
            "season": season, "week": week, "sleeper_id": str(x.sleeper_id), "gsis_id": x.gsis_id, "name": x.full_name,
            "position": x.position, "team": x.team, "opp": x.opp,
            "kickoff": x.kickoff.isoformat() if hasattr(x.kickoff, "isoformat") else None,
            "injury_status": x.report_status if isinstance(x.report_status, str) else None,
            "state": x.state, "state_v3": x.state_v3 if isinstance(x.state_v3, str) else None, "state_hash": x.state_hash, "built_at": started.isoformat(),
            "state_v4": x.state_v4 if isinstance(x.state_v4, str) else None,
            "injury_source": x.injury_source if isinstance(x.injury_source, str) else None,
            "injury_final": bool(x.injury_final),
        } for x in cards.itertuples() if isinstance(x.sleeper_id, str) and x.sleeper_id]
        if DRY:
            log(f"DRY_RUN: would upsert {len(proj)} projections and {len(card_rows)} cards")
            print(card_rows[0]["state"] if card_rows else "(no cards)")
            return
        db.upsert("players", players, "sleeper_id")
        db.upsert("projections", proj, "season,week,sleeper_id")
        try:
            db.upsert("cards", card_rows, "season,week,sleeper_id")
        except RuntimeError as e:  # the injury and v4 columns aren't in the database yet: save the cards without them
            if not any(c in str(e) for c in NEW_CARD_COLUMNS):
                raise
            log(f"cards: new columns missing in Supabase, saving without them ({str(e)[:120]})")
            db.upsert("cards", [{k: v for k, v in r.items() if k not in NEW_CARD_COLUMNS} for r in card_rows], "season,week,sleeper_id")
        db.insert("job_runs", {**run, "season": season, "week": week, "finished_at": datetime.now(timezone.utc).isoformat(),
                               "ok": True, "cards": len(card_rows), "projections": len(proj)})
        log(f"done: {len(proj)} projections, {len(card_rows)} cards")
        try:  # score the model on weeks that have finished; a failure here never fails the refresh
            grade.run(db, season, week, log=log)
        except Exception as e:
            log(f"grading skipped: {e}")
    except Exception as e:
        traceback.print_exc()
        if not DRY:
            try:
                db.insert("job_runs", {**run, "season": season, "week": week, "finished_at": datetime.now(timezone.utc).isoformat(),
                                       "ok": False, "message": str(e)[:500]})
            except Exception:
                pass
        sys.exit(1)


if __name__ == "__main__":
    main()
