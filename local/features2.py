"""Extra inputs for the gradient-boosting model, shared by build.py (training) and live.py (this week's calls)
so both compute them the same way. None of these go on the player cards: the Unsloth model's input is unchanged.

  per game  adj_ppr       PPR points divided by how generous that opponent had been to the position so far
                          (season to date, before that game), so 20 points against a stingy defense counts for more
  rolled    l1_*, szn_*   last-game and season-to-date versions of snaps, target share, targets, carries and adj_ppr
                          (callers roll them over prior games only, like the existing l3_ = last-3 averages)
  team      vac_targets   last-3 targets per game of teammates ruled Out/Doubtful this week (opportunity left behind)
            vac_carries   same for carries
            qb_out        the team's main QB (most pass attempts over his last 3) is ruled Out/Doubtful
  depth     depth_order   1 = top of his team's depth chart at his position (WR1, WR2, ...), from the last chart
                          published before kickoff
            depth_change  change from his previous game week (negative = moved up)
  weather   outdoor, temp_f, wind_mph, precip_mm   at kickoff, from Open-Meteo (historical archive for past games,
                          forecast for upcoming ones). Indoor games get wind 0 and precipitation 0.
"""
import json, ssl, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

SKILL = ["QB", "RB", "WR", "TE"]
TREND = ["offense_pct", "target_share", "targets", "carries", "adj_ppr"]
NEWS_OUT = {"Out", "Doubtful"}

# feature groups, so the backtest can switch each one on and off
GROUPS = {
    "adjusted": ["l3_adj_ppr", "l1_adj_ppr", "szn_adj_ppr"],
    "trend": [f"{p}_{c}" for p in ("l1", "szn") for c in TREND if c != "adj_ppr"],
    "teammates": ["vac_targets", "vac_carries", "qb_out"],
    "depth": ["depth_order", "depth_change"],
    "weather": ["outdoor", "temp_f", "wind_mph", "precip_mm"],
}
ALL_NEW = [c for cols in GROUPS.values() for c in cols]


# ------------------------------------------------------------------ opponent-adjusted points
def add_adjusted_points(st: pd.DataFrame) -> pd.DataFrame:
    """Add sos (opponent generosity factor) and adj_ppr to a game log with season/week/opponent_team/position/ppr.
    The factor for a game uses only that defense's earlier games that season, so it never looks ahead."""
    a = (st.dropna(subset=["opponent_team"])
         .groupby(["season", "week", "opponent_team", "position"], as_index=False).ppr.sum())
    a = a.sort_values(["season", "opponent_team", "position", "week"])
    a["prior"] = (a.groupby(["season", "opponent_team", "position"]).ppr
                  .transform(lambda s: s.shift(1).expanding(min_periods=2).mean()))
    league = a.groupby(["season", "week", "position"]).prior.transform("mean")
    a["sos"] = (a.prior / league).clip(0.7, 1.4)
    keys = ["season", "week", "opponent_team", "position"]
    st = st.drop(columns=["sos", "adj_ppr"], errors="ignore").merge(a[keys + ["sos"]], on=keys, how="left")
    st["sos"] = st.sos.fillna(1.0)
    st["adj_ppr"] = st.ppr / st.sos
    return st


# ------------------------------------------------------------------ injured teammates
def teammate_vacancy(cand: pd.DataFrame, keys: list, out_statuses=NEWS_OUT) -> pd.DataFrame:
    """Opportunity left by teammates ruled out this week. cand: one row per rostered player with team keys,
    report_status, position and last-3 usage (l3_targets, l3_carries, l3_attempts)."""
    c = cand.copy()
    out = c.report_status.isin(out_statuses)
    grp = [c[k] for k in keys]
    for src, dst in (("l3_targets", "vac_targets"), ("l3_carries", "vac_carries")):
        v = c[src].fillna(0.0).where(out, 0.0)
        c[dst] = v.groupby(grp).transform("sum") - v          # leave out the player himself
    qb = c[(c.position == "QB") & c.l3_attempts.notna()]
    lead = qb.sort_values("l3_attempts").drop_duplicates(keys, keep="last")
    lead = lead[lead.report_status.isin(out_statuses)][keys + ["gsis_id"]].rename(columns={"gsis_id": "_lead_qb"})
    c = c.drop(columns="qb_out", errors="ignore").merge(lead, on=keys, how="left")
    c["qb_out"] = (c._lead_qb.notna() & (c._lead_qb != c.gsis_id)).astype(float)
    return c.drop(columns="_lead_qb")


# ------------------------------------------------------------------ kickoff times
def kickoffs(sched: pd.DataFrame) -> pd.DataFrame:
    """One row per team per regular-season game: season, week, team, game_id, kick (UTC)."""
    s = sched[sched.game_type == "REG"].copy()
    s["home_team"] = s.home_team.replace({"OAK": "LV"}); s["away_team"] = s.away_team.replace({"OAK": "LV"})
    local = pd.to_datetime(s.gameday + " " + s.gametime.fillna("13:00"))
    s["kick"] = local.dt.tz_localize("America/New_York", ambiguous="NaT", nonexistent="shift_forward").dt.tz_convert("UTC")
    k = pd.concat([s.assign(team=s.home_team), s.assign(team=s.away_team)])
    return k[["season", "week", "team", "game_id", "kick"]].astype({"season": "int64", "week": "int64"})


# ------------------------------------------------------------------ depth charts
def depth_table(weekly, daily, kick: pd.DataFrame) -> pd.DataFrame:
    """season, week, team, gsis_id, position, depth_order, depth_change.
    weekly: nflverse depth charts up to 2024 (one chart per game week).
    daily:  nflverse depth charts from 2025 (dated snapshots); the last snapshot before kickoff is used.
    Both are turned into the same order: 1 = first at his position on his team, 2 = next, ..."""
    parts = []
    if weekly is not None and len(weekly):
        o = weekly[(weekly.game_type == "REG") & (weekly.formation == "Offense") & weekly.depth_position.isin(SKILL)]
        o = o.dropna(subset=["gsis_id"]).reset_index(drop=True)
        o = o.assign(team=o.club_code.replace({"OAK": "LV"}), position=o.depth_position,
                     season=o.season.astype("int64"), week=o.week.astype("int64"),
                     d=pd.to_numeric(o.depth_team, errors="coerce"), row=np.arange(len(o)))
        o = o.sort_values(["d", "row"]).drop_duplicates(["season", "week", "team", "gsis_id", "position"])
        o["depth_order"] = o.groupby(["season", "week", "team", "position"]).cumcount() + 1
        parts.append(o[["season", "week", "team", "gsis_id", "position", "depth_order"]])
    if daily is not None and len(daily):
        n = daily[daily.pos_abb.isin(SKILL)].dropna(subset=["gsis_id"]).copy()
        n["snap"] = pd.to_datetime(n.dt, utc=True)
        n["team"] = n.team.replace({"OAK": "LV"})
        snaps = n[["team", "snap"]].drop_duplicates().sort_values("snap")
        kk = kick.dropna(subset=["kick"]).sort_values("kick")
        kk = kk[kk.kick >= snaps.snap.min()] if len(snaps) else kk.iloc[:0]
        m = pd.merge_asof(kk, snaps, left_on="kick", right_on="snap", by="team", direction="backward")
        m = m[m.snap.notna() & ((m.kick - m.snap) <= pd.Timedelta(days=10))]   # a chart from that week, not stale
        r = n.merge(m[["season", "week", "team", "snap"]], on=["team", "snap"])
        r = r.assign(position=r.pos_abb, d=pd.to_numeric(r.pos_rank, errors="coerce"))
        r = r.sort_values("d").drop_duplicates(["season", "week", "team", "gsis_id", "position"])
        r["depth_order"] = r.groupby(["season", "week", "team", "position"]).cumcount() + 1
        parts.append(r[["season", "week", "team", "gsis_id", "position", "depth_order"]])
    if not parts:
        return pd.DataFrame(columns=["season", "week", "team", "gsis_id", "position", "depth_order", "depth_change"])
    t = pd.concat(parts).astype({"season": "int64", "week": "int64"})
    t = t.sort_values(["gsis_id", "season", "week"])
    t["depth_change"] = t.groupby(["gsis_id", "season", "position"]).depth_order.diff()
    return t.drop_duplicates(["season", "week", "gsis_id", "position"])


# ------------------------------------------------------------------ weather
# Home stadium coordinates (city-level precision is plenty for weather). Neutral-site games get no weather.
COORDS = {
    "ARI": (33.528, -112.263), "ATL": (33.755, -84.401), "BAL": (39.278, -76.623), "BUF": (42.774, -78.787),
    "CAR": (35.226, -80.853), "CHI": (41.862, -87.617), "CIN": (39.095, -84.516), "CLE": (41.506, -81.700),
    "DAL": (32.748, -97.093), "DEN": (39.744, -105.020), "DET": (42.340, -83.046), "GB": (44.501, -88.062),
    "HOU": (29.685, -95.411), "IND": (39.760, -86.164), "JAX": (30.324, -81.637), "KC": (39.049, -94.484),
    "LV": (36.091, -115.184), "LAC": (33.953, -118.339), "LA": (33.953, -118.339), "MIA": (25.958, -80.239),
    "MIN": (44.974, -93.258), "NE": (42.091, -71.264), "NO": (29.951, -90.081), "NYG": (40.813, -74.074),
    "NYJ": (40.813, -74.074), "PHI": (39.901, -75.168), "PIT": (40.447, -80.016), "SF": (37.403, -121.970),
    "SEA": (47.595, -122.332), "TB": (27.976, -82.503), "TEN": (36.166, -86.771), "WAS": (38.908, -76.864),
}
SEASON_COORDS = {(2019, "OAK"): (37.752, -122.201), (2019, "LV"): (37.752, -122.201),
                 (2019, "LAC"): (33.864, -118.261), (2019, "LA"): (34.014, -118.288)}
HOURLY = "temperature_2m,wind_speed_10m,precipitation"
_SSL = None


def _ssl():
    global _SSL
    if _SSL is None:
        try:
            import certifi
            _SSL = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            _SSL = ssl.create_default_context()
    return _SSL


def _fetch(base, lat, lon, start, end):
    url = (f"{base}?latitude={lat}&longitude={lon}&start_date={start}&end_date={end}&hourly={HOURLY}"
           "&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=mm&timezone=GMT")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "startsit"}),
                                        timeout=60, context=_ssl()) as r:
                h = json.load(r)["hourly"]
            return pd.DataFrame({"time": pd.to_datetime(h["time"], utc=True), "temp_f": h["temperature_2m"],
                                 "wind_mph": h["wind_speed_10m"], "precip_mm": h["precipitation"]})
        except Exception as e:  # noqa: BLE001  (rate limit or network blip: back off and retry)
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))


def _hourly(lat, lon, start, end, now):
    """Hourly weather for [start, end] (dates): the reanalysis archive for days at least a week old, the forecast
    service (which also keeps the recent past) for the rest."""
    split = (now - timedelta(days=8)).date()
    out = []
    if start <= split:
        out.append(_fetch("https://archive-api.open-meteo.com/v1/archive", lat, lon, start, min(end, split)))
    if end > split:
        out.append(_fetch("https://api.open-meteo.com/v1/forecast", lat, lon, max(start, split + timedelta(days=1)), end))
    return pd.concat(out) if out else pd.DataFrame(columns=["time", "temp_f", "wind_mph", "precip_mm"])


def game_weather(sched: pd.DataFrame, now=None, verbose=False) -> pd.DataFrame:
    """game_id, outdoor, temp_f, wind_mph, precip_mm (mean over the kickoff hour and the next two).
    Only games that kick off within the next 15 days get weather; later ones are left missing."""
    now = now or datetime.now(timezone.utc)
    s = sched[sched.game_type == "REG"].copy()
    s["home"] = s.home_team.replace({"OAK": "LV"})
    s["kick"] = s.game_id.map(kickoffs(sched).drop_duplicates("game_id").set_index("game_id").kick)
    s["outdoor"] = (~s.roof.isin(["dome", "closed"])).astype(float)
    s["neutral"] = s.location.eq("Neutral")
    res = s[["game_id", "outdoor"]].assign(temp_f=np.nan, wind_mph=np.nan, precip_mm=np.nan).set_index("game_id")
    indoor = s.outdoor == 0
    res.loc[s.game_id[indoor], ["wind_mph", "precip_mm"]] = 0.0
    todo = s[~indoor & ~s.neutral & s.kick.notna() & (s.kick <= now + timedelta(days=15))].copy()
    todo["ll"] = [SEASON_COORDS.get((y, t), COORDS.get(t)) for y, t in zip(todo.season, todo.home)]
    todo = todo[todo.ll.notna()]
    for (ll, season), g in todo.groupby(["ll", "season"]):
        if verbose:
            print(f"  weather {g.home.iloc[0]} {season}: {len(g)} games", file=sys.stderr)
        h = _hourly(ll[0], ll[1], g.kick.min().date(), (g.kick.max() + timedelta(hours=3)).date(), now)
        if h.empty:
            continue
        h = h.set_index("time").sort_index()
        for gid, k in zip(g.game_id, g.kick):
            w = h.loc[k.floor("h"): k.floor("h") + timedelta(hours=2)]
            if len(w):
                res.loc[gid, ["temp_f", "wind_mph", "precip_mm"]] = w[["temp_f", "wind_mph", "precip_mm"]].mean().values
        time.sleep(0.2)
    return res.reset_index()


def team_weather(sched: pd.DataFrame, weather: pd.DataFrame) -> pd.DataFrame:
    """Spread game weather to both teams: season, week, team + weather columns."""
    k = kickoffs(sched)
    return k.merge(weather, on="game_id", how="left")[["season", "week", "team"] + GROUPS["weather"]]
