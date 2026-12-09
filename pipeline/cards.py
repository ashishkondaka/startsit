"""Build start/sit player cards for one NFL week, in exactly the format the model was trained on.

  form, usage, opponent defense  nflverse stats through the previous week
  opportunity                    expected PPR from usage and red-zone plays (nflverse ff_opportunity, play-by-play)
  spread and implied team total  nflverse schedule lines for this week
  injury status and practice     official NFL report if nflverse has this week, else Sleeper's live feed
  teammate news                  key teammates ruled Out or Doubtful
"""
import hashlib
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import nflreadpy as nfl

from cardtext import make_text
from extra import EXTRA, add_to_stats
import sleeper

SKILL = ["QB", "RB", "WR", "TE"]
MIN_PPG = {"QB": 12.0, "RB": 7.0, "WR": 7.0, "TE": 5.5}
USAGE = ["targets", "carries", "attempts", "target_share", "air_yards_share", "offense_pct", "rushing_yards", "passing_yards"] + EXTRA
OUT_STATUSES = {"Out", "IR", "PUP", "Sus", "NA", "COV"}
ET = ZoneInfo("America/New_York")


def _pd(x):
    return x.to_pandas()


def player_form(stats, snaps, players, season, week, ffopp, pbp):
    st = stats[(stats.season_type == "REG") & stats.position.isin(SKILL)].copy()
    st = st.rename(columns={"player_id": "gsis_id"})
    st["ppr"] = st.fantasy_points_ppr.fillna(0)
    pfr2gsis = players.dropna(subset=["pfr_id", "gsis_id"]).drop_duplicates("pfr_id").set_index("pfr_id").gsis_id
    sn = snaps[snaps.game_type == "REG"].copy()
    sn["gsis_id"] = sn.pfr_player_id.map(pfr2gsis)
    sn = sn.dropna(subset=["gsis_id"]).groupby(["gsis_id", "season", "week"], as_index=False).offense_pct.max()
    st = st.merge(sn, on=["gsis_id", "season", "week"], how="left")
    st["season"] = st.season.astype("int64"); st["week"] = st.week.astype("int64")
    st = add_to_stats(st, ffopp, pbp)  # expected points and red-zone work, as in training (extra.py)

    prev = st[st.season == season - 1].groupby("gsis_id").ppr.mean().rename("prev_szn_ppg")
    cur = st[(st.season == season) & (st.week < week)].sort_values(["gsis_id", "week"])
    g = cur.groupby("gsis_id")
    form = pd.DataFrame({
        "l4_ppg": g.ppr.apply(lambda s: s.tail(4).mean()),
        "last_ppr": g.ppr.last(),
        "szn_ppg": g.ppr.mean(),
        "games_prior": g.size(),
        "form_week": g.week.max(),
    })
    for c in USAGE:
        form[f"l3_{c}"] = g[c].apply(lambda s: s.tail(3).mean())
    return form.join(prev, how="outer"), st


def defense_vs_pos(st, season, week):
    a = st[(st.season == season) & (st.week < week)]
    a = a.groupby(["week", "opponent_team", "position"], as_index=False).ppr.sum()
    a = a.groupby(["opponent_team", "position"], as_index=False).ppr.mean().rename(columns={"ppr": "allowed_std", "opponent_team": "opp"})
    a["n_def"] = a.groupby("position").opp.transform("size")
    a["dvp_rank"] = a.groupby("position").allowed_std.rank(ascending=False, method="min")
    return a[a.n_def >= 20]


def week_games(sched, season, week):
    s = sched[(sched.season == season) & (sched.week == week) & (sched.game_type == "REG")]
    home = s.assign(team=s.home_team, opp=s.away_team, is_home=True, team_spread=s.spread_line,
                    implied=(s.total_line + s.spread_line) / 2)
    away = s.assign(team=s.away_team, opp=s.home_team, is_home=False, team_spread=-s.spread_line,
                    implied=(s.total_line - s.spread_line) / 2)
    g = pd.concat([home, away])
    g["kickoff"] = pd.to_datetime(g.gameday + " " + g.gametime.fillna("13:00")).dt.tz_localize(ET)
    g["kicked_off"] = g.kickoff <= datetime.now(timezone.utc)
    return g[["team", "opp", "is_home", "team_spread", "implied", "total_line", "kickoff", "kicked_off"]]


def current_week(sched, season):
    reg = sched[(sched.season == season) & (sched.game_type == "REG")]
    open_weeks = reg[reg.home_score.isna()].week
    return int(open_weeks.min()) if len(open_weeks) else int(reg.week.max())


def load_schedule(season):
    sched = _pd(nfl.load_schedules([season]))
    for c in ("home_team", "away_team"):
        sched[c] = sched[c].replace({"OAK": "LV"})
    return sched


def card_state(x, market=True):
    """The text the model reads. market=False is the v2 card; True adds outside opinions when the row has them (v3)."""
    return "\n".join(l for l in make_text(x, market=market).split("\n") if not l.startswith("Decision:"))


def state_hash(*texts):
    return hashlib.sha1("\n--\n".join(t for t in texts if t).encode()).hexdigest()[:16]


def build_week_cards(season, week, sleeper_ids=None, include_relevant=True, injuries="auto", log=print):
    """Return one row per player with a model-ready `state` card.

    sleeper_ids: players that must get a card if possible (e.g. rostered or top free agents).
    include_relevant: also add every fantasy-relevant player by recent form.
    """
    sched = load_schedule(season)
    stats = _pd(nfl.load_player_stats([season - 1, season]))
    snaps = _pd(nfl.load_snap_counts([season]))
    players = _pd(nfl.load_players())
    ros = _pd(nfl.load_rosters_weekly([season]))
    ffopp = _pd(nfl.load_ff_opportunity([season]))
    pbp = _pd(nfl.load_pbp([season]))
    form, st = player_form(stats, snaps, players, season, week, ffopp, pbp)
    dvp = defense_vs_pos(st, season, week)
    games = week_games(sched, season, week)

    r = ros[(ros.game_type == "REG") & ros.position.isin(SKILL) & (ros.week <= week)].dropna(subset=["gsis_id"])
    r = r.sort_values("week").drop_duplicates("gsis_id", keep="last")
    r = r[r.status.isin(["ACT", "INA"])].copy()
    r["sleeper_id"] = r.sleeper_id.astype("string").str.replace(r"\.0$", "", regex=True)
    cand = r[["gsis_id", "sleeper_id", "full_name", "position", "team"]].merge(form, left_on="gsis_id", right_index=True, how="left")

    inj = pd.DataFrame()
    if injuries in ("auto", "nflverse"):
        try:
            ij = _pd(nfl.load_injuries([season]))
            ij = ij[(ij.week == week) & (ij.game_type == "REG")]
            if len(ij):
                if "date_modified" in ij:
                    ij = ij.sort_values("date_modified")
                inj = ij.drop_duplicates("gsis_id", keep="last")[["gsis_id", "report_status", "report_primary_injury", "practice_status"]]
                log(f"injuries: official NFL report for week {week} ({len(inj)} players)")
        except Exception as e:  # report not published yet
            log(f"injuries: nflverse unavailable ({e})")
    if inj.empty and injuries != "nflverse":
        si = sleeper.injury_table()
        id_map = cand.dropna(subset=["sleeper_id"]).set_index("sleeper_id").gsis_id
        si["gsis_id"] = si.sleeper_id.map(id_map).fillna(si.gsis_from_sleeper)
        inj = si.dropna(subset=["gsis_id"])[["gsis_id", "report_status", "report_primary_injury", "practice_status"]]
        log("injuries: Sleeper live feed")
    if not inj.empty:
        cand = cand.merge(inj.drop_duplicates("gsis_id"), on="gsis_id", how="left")
    for c in ["report_status", "report_primary_injury", "practice_status"]:
        if c not in cand:
            cand[c] = None

    cand = cand.merge(games, on="team", how="left").merge(dvp, on=["opp", "position"], how="left")
    cand["season"], cand["week"] = season, week
    cand["weeks_since_game"] = week - cand.form_week

    key_out = cand[cand.report_status.isin(["Out", "Doubtful"]) & (cand.l4_ppg >= 8)]
    news = (key_out.assign(txt=key_out.full_name + " (" + key_out.position + ", " + key_out.l4_ppg.round(1).astype(str)
                           + " PPR/g, " + key_out.report_status + ")")
            .groupby("team").txt.apply(lambda s: "; ".join(sorted(s))).rename("team_news"))
    cand = cand.merge(news, left_on="team", right_index=True, how="left")
    cand["team_news"] = [("; ".join(t for t in tn.split("; ") if not t.startswith(f"{fn} (")) if isinstance(tn, str) else None)
                         for tn, fn in zip(cand.team_news, cand.full_name)]

    want = pd.Series(False, index=cand.index)
    if sleeper_ids:
        want |= cand.sleeper_id.isin({str(s) for s in sleeper_ids})
    if include_relevant:
        form_ppg = cand.l4_ppg.fillna(cand.prev_szn_ppg)
        want |= ((form_ppg >= cand.position.map(MIN_PPG)) & (cand.l4_ppg.notna() | (week == 1))
                 & (cand.weeks_since_game.isna() | (cand.weeks_since_game <= 4)))
    pick = cand[want & cand.opp.notna() & ~cand.report_status.isin(OUT_STATUSES)]
    pick = pick[pick.l4_ppg.notna() | pick.prev_szn_ppg.notna() | (week == 1)].copy()

    pick["state"] = [card_state(x, market=False) for _, x in pick.iterrows()]
    pick["state_hash"] = [state_hash(s) for s in pick.state]
    log(f"cards: {len(pick)} players for {season} week {week}")
    return pick.reset_index(drop=True)
