"""Build a leak-free weekly START/SIT dataset from nflverse data.

Every feature in a row's text is known before that week's kickoff:
  - recent form and usage come only from earlier games
  - opponent strength is season-to-date through the previous week
  - Vegas lines are the pre-game spread and total
  - injury status is the final pre-game injury report
The label comes from what actually happened that week:
  START = finished inside the starter cutoff for his position (12-team league, PPR)
  SIT   = finished outside it, or did not play.
"""
import json
import polars as pl
import pandas as pd
import numpy as np

from extra import EXTRA, add_to_stats
import os

import features2 as f2

SKILL = ["QB", "RB", "WR", "TE"]
CUTOFF = {"QB": 12, "RB": 24, "WR": 24, "TE": 12}      # weekly finish that counts as a "start"
MIN_PPG = {"QB": 12.0, "RB": 7.0, "WR": 7.0, "TE": 5.5}  # only players a manager would actually weigh
EVAL_SEASON = 2026
# 2026 weeks before this are trained on; this week onward is held out for testing.
# retrain.py moves it forward each week (EVAL_FROM_WEEK env) so the held-out weeks are always the latest four.
EVAL_FROM_WEEK = int(os.environ.get("EVAL_FROM_WEEK", 9))
USAGE_COLS = ["targets", "carries", "attempts", "target_share", "air_yards_share", "offense_pct",
              "rushing_yards", "passing_yards"] + EXTRA + ["adj_ppr"]

stats = pl.read_parquet("raw_stats.parquet").to_pandas()
snaps = pl.read_parquet("raw_snaps.parquet").to_pandas()
inj = pl.read_parquet("raw_inj.parquet").to_pandas()
sched = pl.read_parquet("raw_sched.parquet").to_pandas()
ros = pl.read_parquet("raw_ros.parquet").to_pandas()
players = pl.read_parquet("raw_players.parquet").to_pandas()
ffopp = pl.read_parquet("raw_ffopp.parquet").to_pandas()
pbp = pl.read_parquet("raw_pbp.parquet").to_pandas()

# ---------------------------------------------------------------- game logs
st = stats[(stats.season_type == "REG") & stats.position.isin(SKILL)].copy()
st["ppr"] = st.fantasy_points_ppr.fillna(0)
st = st.rename(columns={"player_id": "gsis_id"})
st["season"] = st.season.astype("int64"); st["week"] = st.week.astype("int64")
_reg = sched[(sched.season == EVAL_SEASON) & (sched.game_type == "REG")]
_final = _reg.groupby("week").home_score.apply(lambda x: x.notna().all())
last_wk = int(_final[_final].index.max()) if _final.any() else 0
if not _final.loc[:last_wk].all():
    last_wk = int(_final[~_final].index.min()) - 1
print("last fully completed week:", last_wk)

# snap share (PFR id -> gsis id)
pfr2gsis = players.dropna(subset=["pfr_id", "gsis_id"]).drop_duplicates("pfr_id").set_index("pfr_id").gsis_id
sn = snaps[snaps.game_type == "REG"].copy()
sn["gsis_id"] = sn.pfr_player_id.map(pfr2gsis)
sn = sn.dropna(subset=["gsis_id"]).groupby(["gsis_id", "season", "week"], as_index=False).offense_pct.max()
st = st.merge(sn, on=["gsis_id", "season", "week"], how="left")
st = add_to_stats(st, ffopp, pbp)  # expected points, red-zone and inside-10 opportunities per game
st = f2.add_adjusted_points(st)    # points scaled by opponent generosity (features2.py)

# weekly positional finish -> label source
st["pos_rank"] = st.groupby(["season", "week", "position"]).ppr.rank(ascending=False, method="first")

# ---------------------------------------------------------------- prior-only player features
st = st.sort_values(["gsis_id", "season", "week"])
g = st.groupby(["gsis_id", "season"])
def prior_roll(col, n):
    return g[col].transform(lambda s: s.shift(1).rolling(n, min_periods=1).mean())
st["l4_ppg"] = prior_roll("ppr", 4)
st["last_ppr"] = g.ppr.shift(1)
st["szn_ppg"] = g.ppr.transform(lambda s: s.shift(1).expanding().mean())
st["games_prior"] = g.cumcount()
for col in USAGE_COLS:
    st[f"l3_{col}"] = prior_roll(col, 3)
# post-game snapshot of each player's form after each game, to roll forward to the next week he's on a roster
feat_cols = ["l4_ppg", "last_ppr", "szn_ppg", "games_prior"] + [c for c in st.columns if c.startswith("l3_")]

# "form after week w" (includes week w) so it can describe any later week, including weeks he missed
st["post_l4"] = g.ppr.transform(lambda s: s.rolling(4, min_periods=1).mean())
st["post_szn"] = g.ppr.transform(lambda s: s.expanding().mean())
st["post_games"] = g.cumcount() + 1
st["post_last"] = st.ppr
post_cols = {"post_l4": "l4_ppg", "post_szn": "szn_ppg", "post_games": "games_prior", "post_last": "last_ppr"}
for col in USAGE_COLS:
    st[f"post_l3_{col}"] = g[col].transform(lambda s: s.rolling(3, min_periods=1).mean())
    post_cols[f"post_l3_{col}"] = f"l3_{col}"
# usage trend: season to date and last game (features2.py)
for col in f2.TREND:
    st[f"post_szn_{col}"] = g[col].transform(lambda s: s.expanding().mean())
    post_cols[f"post_szn_{col}"] = f"szn_{col}"
    st[f"post_l1_{col}"] = st[col]
    post_cols[f"post_l1_{col}"] = f"l1_{col}"

prev_szn = st.groupby(["gsis_id", "season"], as_index=False).ppr.mean().rename(columns={"ppr": "prev_szn_ppg"})
prev_szn["season"] += 1

# ---------------------------------------------------------------- candidate player-weeks (who a manager could start)
sch = sched[sched.game_type == "REG"].replace({"home_team": {"OAK": "LV"}, "away_team": {"OAK": "LV"}})
home = sch.assign(team=sch.home_team, opp=sch.away_team, is_home=True,
                  team_spread=sch.spread_line, implied=(sch.total_line + sch.spread_line) / 2)
away = sch.assign(team=sch.away_team, opp=sch.home_team, is_home=False,
                  team_spread=-sch.spread_line, implied=(sch.total_line - sch.spread_line) / 2)
games = pd.concat([home, away]).astype({"season": "int64", "week": "int64"})[["season", "week", "team", "opp", "is_home", "team_spread", "implied", "total_line"]]

r = ros[(ros.game_type == "REG") & ros.position.isin(SKILL) & ros.status.isin(["ACT", "INA"])]
r = r.assign(team=r.team.replace({"OAK": "LV"}))[["season", "week", "team", "gsis_id", "full_name", "position"]].dropna(subset=["gsis_id"]).drop_duplicates(["season", "week", "gsis_id"])
r["week"] = r.week.astype("int64"); r["season"] = r.season.astype("int64")
cand = r.merge(games, on=["season", "week", "team"], how="inner")  # drops bye weeks
cand = cand[~((cand.season == EVAL_SEASON) & (cand.week > last_wk))]  # only weeks with results

# attach most recent pre-week form (as-of join on player's last game before this week, same season)
post = st[["gsis_id", "season", "week"] + list(post_cols)].rename(columns=post_cols).rename(columns={"week": "form_week"})
cand = cand.sort_values("week")
post["form_week"] = post.form_week.astype("int64"); post = post.sort_values("form_week")
cand["lookup_week"] = (cand.week - 1).astype("int64")
cand = pd.merge_asof(cand.sort_values("lookup_week"), post.sort_values("form_week"),
                     left_on="lookup_week", right_on="form_week", by=["gsis_id", "season"], direction="backward")
cand["weeks_since_game"] = cand.week - cand.form_week
cand = cand.merge(prev_szn, on=["gsis_id", "season"], how="left")

# actual outcome
cand = cand.merge(st[["gsis_id", "season", "week", "ppr", "pos_rank"]], on=["gsis_id", "season", "week"], how="left")
cand["played"] = cand.ppr.notna()
cand["ppr"] = cand.ppr.fillna(0)
cand["label"] = np.where(cand.played & (cand.pos_rank <= cand.position.map(CUTOFF)), "START", "SIT")

# ---------------------------------------------------------------- opponent defense vs position (season to date, prior weeks)
allowed = st.groupby(["season", "week", "opponent_team", "position"], as_index=False).ppr.sum()
allowed = allowed.sort_values(["opponent_team", "position", "season", "week"])
allowed["allowed_std"] = allowed.groupby(["opponent_team", "position", "season"]).ppr.transform(lambda s: s.expanding().mean())
# defense numbers through week w describe week w+1 onward
dvp_rows = []
for (season, pos), grp in allowed.groupby(["season", "position"]):
    for wk in range(2, 19):
        snap_ = grp[grp.week < wk].sort_values("week").groupby("opponent_team").tail(1)
        if len(snap_) < 20:
            continue
        snap_ = snap_.assign(week=wk, dvp_rank=snap_.allowed_std.rank(ascending=False, method="min").astype(int),
                             n_def=len(snap_))
        dvp_rows.append(snap_[["season", "week", "opponent_team", "position", "allowed_std", "dvp_rank", "n_def"]])
dvp = pd.concat(dvp_rows).rename(columns={"opponent_team": "opp"})
cand = cand.merge(dvp, on=["season", "week", "opp", "position"], how="left")

# ---------------------------------------------------------------- injury report (final pre-game report)
ij = inj[inj.game_type == "REG"].copy()
ij["season"] = ij.season.astype("int64"); ij["week"] = ij.week.astype("int64")
ij = (ij.sort_values("date_modified") if "date_modified" in ij else ij).drop_duplicates(["season", "week", "gsis_id"], keep="last")
ij = ij[["season", "week", "gsis_id", "report_status", "report_primary_injury", "practice_status"]]
cand = cand.merge(ij, on=["season", "week", "gsis_id"], how="left")

# teammates ruled Out/Doubtful who mattered (pre-game news that shifts opportunity)
key_out = cand[cand.report_status.isin(["Out", "Doubtful"]) & (cand.l4_ppg >= 8)]
tm_news = (key_out.assign(txt=key_out.full_name + " (" + key_out.position + ", " + key_out.l4_ppg.round(1).astype(str)
                          + " PPR/g, " + key_out.report_status + ")")
           .groupby(["season", "week", "team"]).txt.apply(lambda s: "; ".join(sorted(s))).rename("team_news").reset_index())
cand = cand.merge(tm_news, on=["season", "week", "team"], how="left")
# don't list a player as his own teammate news
cand["team_news"] = cand.apply(lambda x: "; ".join(t for t in str(x.team_news).split("; ") if not t.startswith(f"{x.full_name} ("))
                               if isinstance(x.team_news, str) else None, axis=1)

# ---------------------------------------------------------------- gradient-boosting-only inputs (features2.py; not on the cards)
cand = f2.teammate_vacancy(cand, ["season", "week", "team"])
kick = f2.kickoffs(sched)
depth = f2.depth_table(pd.read_parquet("raw_depth_weekly.parquet"), pd.read_parquet("raw_depth_daily.parquet"), kick)
cand = cand.merge(depth, on=["season", "week", "team", "gsis_id", "position"], how="left")
cand = cand.merge(f2.team_weather(sched, pd.read_parquet("raw_weather.parquet")), on=["season", "week", "team"], how="left")

# ---------------------------------------------------------------- outside opinions (v3 cards): Sleeper, ESPN, FantasyPros
import sources
cand = sources.add_market(cand, sched)
print("share of player-weeks each outside source covers:"); print(sources.coverage(cand).to_string())

# ---------------------------------------------------------------- keep real decisions only
cand = cand[cand.report_status != "Out"]                       # no decision: already ruled out
cand["form_ppg"] = cand.l4_ppg.fillna(cand.prev_szn_ppg)
cand = cand[cand.form_ppg >= cand.position.map(MIN_PPG)]
cand = cand[cand.weeks_since_game.isna() | (cand.weeks_since_game <= 4)]  # long absences = stale form
cand = cand[cand.l4_ppg.notna() | (cand.week == 1)]

# ---------------------------------------------------------------- text
from cardtext import make_text

cand = cand.sort_values(["season", "week", "position", "form_ppg"], ascending=[True, True, True, False]).reset_index(drop=True)
cand["text"] = cand.apply(make_text, axis=1)                                  # v3 card: with outside opinions
cand["text_v2"] = cand.apply(lambda x: make_text(x, market=False), axis=1)   # the card v2 was trained on
cand["text_v1"] = cand.apply(lambda x: make_text(x, market=False, opportunity=False), axis=1)   # and v1
cand["split"] = np.where((cand.season == EVAL_SEASON) & (cand.week >= EVAL_FROM_WEEK), "eval", "train")

# ---------------------------------------------------------------- v4 card: day-by-day practice (pull_practice.py)
# Only when raw_practice.parquet exists; the v1-v3 texts above are unchanged either way.
if os.path.exists("raw_practice.parquet"):
    from pull_practice import practice_days
    prac = pd.read_parquet("raw_practice.parquet")[["season", "week", "gsis_id", "injury_status", "practice_json"]]
    cand = cand.merge(prac, on=["season", "week", "gsis_id"], how="left")
    cand["injury_final"] = True                              # these rows carry each week's final pre-game report

    def v4_text(x, days=None, final=True):
        y = x.copy()
        y["practice_days"] = practice_days(y.practice_json) if days is None else days
        y["injury_final"] = final
        if not isinstance(y.report_status, str) and isinstance(y.injury_status, str):
            y["report_status"] = y.injury_status             # nflverse missed the designation; NFL.com has it
        return make_text(y, practice=True)

    cand["text_v4"] = cand.apply(v4_text, axis=1)
    print(f"v4 cards: practice days for {cand.practice_json.notna().mean():.1%} of player-weeks")
    # Midweek copies (training only): the same player-week as it looked after each earlier practice day, so a v4
    # model also learns from partial weeks, as the site shows them Wednesday and Thursday. The game status stays the
    # final one: midweek, the live cards take it from Sleeper, which usually has it by then.
    mid = []
    for _, x in cand[(cand.split == "train") & cand.practice_json.notna()].iterrows():
        days = practice_days(x.practice_json)
        for k in range(1, len(days)):
            mid.append(x.to_dict() | {"text_v4": v4_text(x, days[:k], final=False), "injury_final": False})
    pd.DataFrame(mid, columns=cand.columns).to_parquet("built_v4_midweek.parquet")
    print(f"v4 midweek training copies: {len(mid)}")

cand.to_parquet("built.parquet")
print(cand.shape, cand.label.value_counts(normalize=True).round(3).to_dict())
