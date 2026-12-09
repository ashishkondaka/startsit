"""Outside opinions for the v3 cards: Sleeper and ESPN projections, FantasyPros expert consensus.

market_table() returns one row per player-week with
  slp_proj, slp_rank     Sleeper projected PPR and its rank at the position that week
  espn_proj, espn_rank   the same from ESPN
  ecr, ecr_best, ecr_worst, ecr_date   FantasyPros average expert rank at the position, the spread, snapshot date
Anything a source doesn't cover is left empty, and the card simply omits it.
"""
import os

import numpy as np
import pandas as pd

SKILL = ["QB", "RB", "WR", "TE"]
COLS = ["slp_proj", "slp_rank", "espn_proj", "espn_rank", "ecr", "ecr_best", "ecr_worst"]


def _ids(d="."):
    ids = pd.read_parquet(os.path.join(d, "raw_ffids.parquet")).dropna(subset=["gsis_id"])
    players = pd.read_parquet(os.path.join(d, "raw_players.parquet"))[["gsis_id", "position", "espn_id"]].dropna(subset=["gsis_id"])
    players["espn_id"] = players.espn_id.astype("string").str.replace(r"\.0$", "", regex=True)
    pos = players.drop_duplicates("gsis_id").set_index("gsis_id").position
    return ids, players, pos


def _ranked(df, col, id_map, pos):
    """Map a source's player ids to gsis ids and rank its projection at each position and week."""
    df = df.assign(gsis_id=df.iloc[:, 2].map(id_map)).dropna(subset=["gsis_id"])
    df = df.assign(position=df.gsis_id.map(pos))
    df = df[df.position.isin(SKILL) & (df[col] > 0)].drop_duplicates(["season", "week", "gsis_id"])
    rank = col.replace("_proj", "_rank")
    df[rank] = df.groupby(["season", "week", "position"])[col].rank(ascending=False, method="min")
    return df[["season", "week", "gsis_id", col, rank]]


def ecr_by_week(ecr, sched):
    """Give each FantasyPros snapshot to the NFL week it ranks: the latest one from Tuesday through Sunday of that week."""
    reg = sched[sched.game_type == "REG"]
    sunday = pd.to_datetime(reg.groupby(["season", "week"]).gameday.agg(lambda s: s.mode().iat[0])).rename("sunday").reset_index()
    out = []
    dates = pd.Series(sorted(ecr.scrape_date.unique()))
    for r in sunday.itertuples():
        ok = dates[(dates >= r.sunday - pd.Timedelta(days=5)) & (dates <= r.sunday)]
        if len(ok):
            out.append(ecr[ecr.scrape_date == ok.iloc[-1]].assign(season=int(r.season), week=int(r.week)))
    return pd.concat(out) if out else ecr.iloc[:0].assign(season=[], week=[])


def market_table(d="."):
    ids, players, pos = _ids(d)
    sched = pd.read_parquet(os.path.join(d, "raw_sched.parquet"))
    out = None

    def add(t):
        nonlocal out
        out = t if out is None else out.merge(t, on=["season", "week", "gsis_id"], how="outer")

    p = os.path.join(d, "raw_sleeper_proj.parquet")
    if os.path.exists(p):
        m = ids.dropna(subset=["sleeper_id"]).drop_duplicates("sleeper_id").set_index("sleeper_id").gsis_id
        add(_ranked(pd.read_parquet(p), "slp_proj", m, pos))
    p = os.path.join(d, "raw_espn_proj.parquet")
    if os.path.exists(p):
        m = pd.concat([players.dropna(subset=["espn_id"]).drop_duplicates("espn_id").set_index("espn_id").gsis_id,
                       ids.dropna(subset=["espn_id"]).drop_duplicates("espn_id").set_index("espn_id").gsis_id])
        add(_ranked(pd.read_parquet(p), "espn_proj", m[~m.index.duplicated()], pos))
    p = os.path.join(d, "raw_fp_ecr.parquet")
    if os.path.exists(p):
        e = ecr_by_week(pd.read_parquet(p), sched)
        by_id = ids.dropna(subset=["fantasypros_id"]).drop_duplicates("fantasypros_id").set_index("fantasypros_id").gsis_id
        by_name = ids.dropna(subset=["merge_name"]).drop_duplicates(["merge_name", "position"])
        by_name = pd.Series(by_name.gsis_id.values, index=by_name.merge_name + "|" + by_name.position)
        name_key = e.mergename.astype("string").str.lower().str.replace(r"[^a-z ]", "", regex=True).str.strip() + "|" + e.pos
        e = e.assign(gsis_id=e.fantasypros_id.map(by_id).fillna(name_key.map(by_name))).dropna(subset=["gsis_id"])
        e = e.rename(columns={"best": "ecr_best", "worst": "ecr_worst", "scrape_date": "ecr_date"})
        add(e.drop_duplicates(["season", "week", "gsis_id"])[["season", "week", "gsis_id", "ecr", "ecr_best", "ecr_worst", "ecr_date"]])
    if out is None:
        return pd.DataFrame(columns=["season", "week", "gsis_id"] + COLS + ["ecr_date"])
    for c in COLS + ["ecr_date"]:
        if c not in out:
            out[c] = np.nan
    return out.astype({"season": "int64", "week": "int64"})


def add_market(cand, sched, d="."):
    """Attach the outside opinions to candidate player-weeks. A consensus snapshot taken after a player's own
    game (Friday snapshot, Thursday game) is dropped for him: it wasn't available before kickoff."""
    cand = cand.merge(market_table(d), on=["season", "week", "gsis_id"], how="left")
    reg = sched[sched.game_type == "REG"]
    g = pd.concat([reg.assign(team=reg.home_team), reg.assign(team=reg.away_team)])
    g = g.assign(team=g.team.replace({"OAK": "LV"}), game_date=pd.to_datetime(g.gameday)).astype({"season": "int64", "week": "int64"})
    cand = cand.merge(g[["season", "week", "team", "game_date"]].drop_duplicates(["season", "week", "team"]),
                      on=["season", "week", "team"], how="left")
    late = cand.ecr_date.notna() & (pd.to_datetime(cand.ecr_date) > cand.game_date)
    cand.loc[late, ["ecr", "ecr_best", "ecr_worst"]] = np.nan
    return cand.drop(columns=["game_date", "ecr_date"])


def coverage(cand):
    """Share of candidate player-weeks each source covers, by season."""
    return cand.groupby("season")[["slp_proj", "espn_proj", "ecr"]].agg(lambda s: round(s.notna().mean(), 2))
