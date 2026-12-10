"""Build start/sit player cards for one NFL week, in exactly the format the model was trained on.

  form, usage, opponent defense  nflverse stats through the previous week
  opportunity                    expected PPR from usage and red-zone plays (nflverse ff_opportunity, play-by-play)
  spread and implied team total  nflverse schedule lines for this week
  injury status and practice     official NFL report team by team (NFL.com page, then nflverse); Sleeper for
                                 clubs that haven't filed, and for designations before a club's final report
  teammate news                  key teammates ruled Out or Doubtful
"""
import hashlib
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import nflreadpy as nfl

from cardtext import make_text
from extra import EXTRA, add_to_stats
import nflcom
import sleeper

SKILL = ["QB", "RB", "WR", "TE"]
MIN_PPG = {"QB": 12.0, "RB": 7.0, "WR": 7.0, "TE": 5.5}
USAGE = ["targets", "carries", "attempts", "target_share", "air_yards_share", "offense_pct", "rushing_yards", "passing_yards"] + EXTRA
OUT_STATUSES = {"Out", "IR", "PUP", "Sus", "NA", "COV"}
LIST_STATUSES = {"IR", "PUP", "Sus", "NA", "COV"}  # reserve lists: never on the practice report, so they come from Sleeper
INJ_COLS = ["report_status", "report_primary_injury", "practice_status"]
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


def card_state(x, market=True, practice=False):
    """The text the model reads. market=False is the v2 card; True adds outside opinions when the row has them (v3);
    practice=True also gives every practice day and whether the report is final (v4)."""
    return "\n".join(l for l in make_text(x, market=market, practice=practice).split("\n") if not l.startswith("Decision:"))


def practice_day(games, now=None):
    """{team: date} for clubs whose practice report from that date is the newest one out right now.

    Reports come out late afternoon, so before 4 PM Eastern the newest report is the previous day's. A club
    practices on the three days before its final report: Wednesday to Friday for a Sunday game, Monday to
    Wednesday for a Thursday game, Thursday to Saturday for a Monday game. Other days get nothing, so a
    Saturday run doesn't record Friday's report again as Saturday's.
    """
    now = now or datetime.now(timezone.utc)
    day = (pd.Timestamp(now).tz_convert(ET) - pd.Timedelta(hours=16)).date()
    out = {}
    for t, k in zip(games.team, games.kickoff):
        if pd.isna(k):
            continue
        kd = pd.Timestamp(k).tz_convert(ET).date()
        last = 1 if pd.Timestamp(k).tz_convert(ET).dayofweek == 3 else 2
        if 0 < (kd - day).days and (kd - day).days - last in (0, 1, 2):
            out[t] = day.isoformat()
    return out


def state_hash(*texts):
    return hashlib.sha1("\n--\n".join(t for t in texts if t).encode()).hexdigest()[:16]


def final_report_teams(games, now=None):
    """Clubs whose final injury report (the one with game designations) should be out by now.

    A club files its final report on its last practice day: two days before the game, or the day before a
    Thursday game. Reports come out late afternoon, so the cut-off is 4 PM Eastern that day.
    """
    now = now or datetime.now(timezone.utc)
    g = games.dropna(subset=["kickoff"])
    k = g.kickoff.dt.tz_convert(ET)
    days_before = k.dt.dayofweek.eq(3).map({True: 1, False: 2})
    due = (k.dt.normalize() - pd.to_timedelta(days_before, unit="D")) + pd.Timedelta(hours=16)
    return set(g.team[due <= now])


def official_report(cand, season, week, injuries="auto", log=print):
    """Official report rows keyed by gsis_id, and {team: source} for every club that has filed this week.

    NFL.com's page comes first because it updates the day a club files; nflverse fills clubs the page
    doesn't have. A club with no rows in either hasn't filed yet.
    """
    frames, sources = [], {}
    if injuries in ("auto", "nflcom"):
        try:
            page = nflcom.report(season, week)
            key = cand[["gsis_id", "team", "full_name"]].assign(k=cand.full_name.map(nflcom.name_key))
            m = page.assign(k=page.full_name.map(nflcom.name_key)).merge(key[["gsis_id", "team", "k"]], on=["team", "k"], how="left")
            skill = m.position.isin(SKILL)
            missed = m[skill & m.gsis_id.isna()]
            if len(missed):
                log(f"injuries: {len(missed)} NFL.com skill players not matched to a roster: "
                    + ", ".join((missed.full_name + " " + missed.team).head(10)))
            frames.append(m.dropna(subset=["gsis_id"])[["gsis_id", "team"] + INJ_COLS])
            sources.update({t: "nfl.com" for t in page.team.unique()})
        except Exception as e:
            log(f"injuries: NFL.com page unavailable ({e})")
    if injuries in ("auto", "nflverse"):
        try:
            ij = _pd(nfl.load_injuries([season]))
            ij = ij[(ij.week == week) & (ij.game_type == "REG") & ~ij.team.isin(sources)]
            frames.append(ij.drop_duplicates("gsis_id", keep="last")[["gsis_id", "team"] + INJ_COLS])
            sources.update({t: "nflverse" for t in ij.team.unique()})
        except Exception as e:  # report not published yet
            log(f"injuries: nflverse unavailable ({e})")
    frames = [f for f in frames if len(f)]
    official = pd.concat(frames) if frames else pd.DataFrame(columns=["gsis_id", "team"] + INJ_COLS)
    return official.drop_duplicates("gsis_id"), sources


def merge_injuries(cand, official, sources, live, final_teams):
    """Put one injury status, injury and practice level on each candidate, club by club.

    Clubs that have filed use the official report. Before a club's final report, a player without an
    official designation takes Sleeper's (beat reporters' news reaches Sleeper first); after it, only
    reserve-list statuses (IR, PUP, suspended) come from Sleeper, since those players are never on the
    practice report. Clubs that haven't filed use Sleeper for everything, as before.
    """
    out = cand.drop(columns=[c for c in INJ_COLS if c in cand], errors="ignore").copy()
    off = official.drop_duplicates("gsis_id").set_index("gsis_id")
    lv = live.drop_duplicates("gsis_id").set_index("gsis_id")
    filed = out.team.isin(set(sources))
    final = out.team.isin(set(final_teams))
    for c in INJ_COLS:
        o = out.gsis_id.map(off[c]) if len(off) else pd.Series(None, index=out.index, dtype=object)
        l = out.gsis_id.map(lv[c]) if len(lv) else pd.Series(None, index=out.index, dtype=object)
        out[c] = o.where(filed, l).astype(object)
        out[c] = out[c].where(out[c].notna(), None)
    l_status = out.gsis_id.map(lv["report_status"]) if len(lv) else pd.Series(None, index=out.index, dtype=object)
    l_injury = out.gsis_id.map(lv["report_primary_injury"]) if len(lv) else pd.Series(None, index=out.index, dtype=object)
    take = filed & out.report_status.isna() & l_status.notna() & (~final | l_status.isin(LIST_STATUSES))
    out.loc[take, "report_status"] = l_status[take]
    fill_inj = out.report_status.notna() & out.report_primary_injury.isna() & l_injury.notna()
    out.loc[fill_inj, "report_primary_injury"] = l_injury[fill_inj]
    out["injury_source"] = [sources.get(t) if f else ("sleeper" if pd.notna(s) or pd.notna(p) else None)
                            for t, f, s, p in zip(out.team, filed, out.report_status, out.practice_status)]
    out.loc[take, "injury_source"] = out.loc[take, "injury_source"] + "+sleeper"
    out["injury_final"] = filed & final
    return out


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

    final_teams = final_report_teams(games)
    official, sources = official_report(cand, season, week, injuries, log)
    live = pd.DataFrame(columns=["gsis_id"] + INJ_COLS)
    if injuries != "nflverse":
        try:
            si = sleeper.injury_table()
            id_map = cand.dropna(subset=["sleeper_id"]).set_index("sleeper_id").gsis_id
            si["gsis_id"] = si.sleeper_id.map(id_map).fillna(si.gsis_from_sleeper)
            live = si.dropna(subset=["gsis_id"])[["gsis_id"] + INJ_COLS]
        except Exception as e:
            log(f"injuries: Sleeper feed unavailable ({e})")
    cand = merge_injuries(cand, official, sources, live, final_teams)
    by_src = cand.injury_source.value_counts().to_dict()
    log(f"injuries: {len(sources)} clubs on the official report ({len(final_teams & set(sources))} final); "
        f"card players by source {by_src}")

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
