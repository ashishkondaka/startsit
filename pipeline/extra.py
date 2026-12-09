"""Per-game opportunity features shared by build.py (training) and live.py (this week's cards).

For every player-game (regular season) this gives:
  xfp       expected PPR points from his usage (nflverse ff_opportunity: what an average player
            would score with the same targets, carries, air yards, field position)
  rz_opps   red-zone opportunities: targets + carries + pass attempts snapped inside the opponent's 20
  i10_opps  the same, inside the opponent's 10
Two-point tries are left out. Callers roll these over prior games only, like the other usage stats.
"""
import pandas as pd

EXTRA = ["xfp", "rz_opps", "i10_opps"]


def opportunity(ffopp: pd.DataFrame, pbp: pd.DataFrame) -> pd.DataFrame:
    o = ffopp.rename(columns={"player_id": "gsis_id"})
    o = o.assign(season=o.season.astype("int64"), week=o.week.astype("int64"))
    o = (o.dropna(subset=["gsis_id"]).groupby(["gsis_id", "season", "week"], as_index=False)
         .total_fantasy_points_exp.sum().rename(columns={"total_fantasy_points_exp": "xfp"}))

    p = pbp[(pbp.season_type == "REG") & pbp.play_type.isin(["pass", "run"]) & (pbp.two_point_attempt != 1)
            & pbp.yardline_100.le(20)].copy()
    p["season"] = p.season.astype("int64"); p["week"] = p.week.astype("int64")
    ids = pd.concat([
        p[["season", "week", "yardline_100", "receiver_player_id"]].rename(columns={"receiver_player_id": "gsis_id"}),
        p[["season", "week", "yardline_100", "rusher_player_id"]].rename(columns={"rusher_player_id": "gsis_id"}),
        p[p.play_type == "pass"][["season", "week", "yardline_100", "passer_player_id"]].rename(columns={"passer_player_id": "gsis_id"}),
    ]).dropna(subset=["gsis_id"])
    ids["i10"] = ids.yardline_100 <= 10
    rz = ids.groupby(["gsis_id", "season", "week"]).agg(rz_opps=("i10", "size"), i10_opps=("i10", "sum")).reset_index()
    return o.merge(rz, on=["gsis_id", "season", "week"], how="outer")


def add_to_stats(st: pd.DataFrame, ffopp: pd.DataFrame, pbp: pd.DataFrame) -> pd.DataFrame:
    """Merge per-game opportunity onto a game log keyed by gsis_id/season/week. Played games with no
    red-zone plays get 0; xfp stays missing only if nflverse has no row for that game."""
    st = st.drop(columns=[c for c in EXTRA if c in st.columns]).merge(
        opportunity(ffopp, pbp), on=["gsis_id", "season", "week"], how="left")
    st[["rz_opps", "i10_opps"]] = st[["rz_opps", "i10_opps"]].fillna(0)
    # no target, carry or pass attempt -> no expected points; otherwise a gap means nflverse hasn't processed
    # that game yet (e.g. the week in progress), so leave it missing and let rolling means skip it
    touches = sum(st[c].fillna(0) for c in ("targets", "carries", "attempts"))
    st.loc[st.xfp.isna() & (touches == 0), "xfp"] = 0.0
    return st
