"""Outside opinions for this week's cards (v3 format): Sleeper and ESPN projections, FantasyPros expert consensus.

Mirrors local/sources.py, which builds the same columns for the training data. Each source fails soft: if one
can't be reached, the cards simply don't carry it.
"""
import json, time, urllib.request

import nflreadpy as nfl
import numpy as np
import pandas as pd

SKILL = ["QB", "RB", "WR", "TE"]
COLS = ["slp_proj", "slp_rank", "espn_proj", "espn_rank", "ecr", "ecr_best", "ecr_worst"]


def _rank(df, col):
    df = df[df.position.isin(SKILL) & (df[col] > 0)].drop_duplicates("gsis_id").copy()
    df[col.replace("_proj", "_rank")] = df.groupby("position")[col].rank(ascending=False, method="min")
    return df.drop(columns="position")


def _espn(season, week):
    flt = json.dumps({"players": {"limit": 3000, "filterSlotIds": {"value": [0, 2, 4, 6]},
                                  "sortPercOwned": {"sortPriority": 1, "sortAsc": False}}})
    url = (f"https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{season}/segments/0/leaguedefaults/3"
           f"?scoringPeriodId={week}&view=kona_player_info")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (startsit)", "X-Fantasy-Filter": flt, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        data = json.load(r)
    rows = []
    for p in data.get("players", []):
        pl = p.get("player") or {}
        for s in pl.get("stats") or []:
            if s.get("statSourceId") == 1 and s.get("statSplitTypeId") == 1 and s.get("seasonId") == season \
                    and s.get("scoringPeriodId") == week and s.get("appliedTotal") is not None:
                rows.append({"espn_id": str(pl["id"]), "espn_proj": float(s["appliedTotal"])})
    return pd.DataFrame(rows, columns=["espn_id", "espn_proj"])


def add_live(cards, season, week, sleeper_proj, sched, log=print):
    """cards: this week's card table (gsis_id, sleeper_id, position, team). sleeper_proj: rows from weekly_job
    (sleeper_id, position, pts_ppr). Returns cards with the COLS added."""
    ids = nfl.load_ff_playerids().to_pandas().dropna(subset=["gsis_id"])
    for c in ("sleeper_id", "espn_id", "fantasypros_id"):
        ids[c] = ids[c].astype("string").str.replace(r"\.0$", "", regex=True)
    players = nfl.load_players().to_pandas()[["gsis_id", "position", "espn_id"]].dropna(subset=["gsis_id"])
    players["espn_id"] = players.espn_id.astype("string").str.replace(r"\.0$", "", regex=True)
    pos = players.drop_duplicates("gsis_id").set_index("gsis_id").position
    out = cards.copy()

    try:   # Sleeper: already downloaded for the lineup math
        m = ids.dropna(subset=["sleeper_id"]).drop_duplicates("sleeper_id").set_index("sleeper_id").gsis_id
        s = pd.DataFrame([{"gsis_id": m.get(str(r["sleeper_id"])), "slp_proj": r.get("pts_ppr")} for r in sleeper_proj]).dropna()
        s["position"] = s.gsis_id.map(pos)
        out = out.merge(_rank(s, "slp_proj"), on="gsis_id", how="left")
    except Exception as e:
        log(f"market: Sleeper projections skipped: {e}")

    try:
        e = _espn(season, week)
        m = pd.concat([players.dropna(subset=["espn_id"]).drop_duplicates("espn_id").set_index("espn_id").gsis_id,
                       ids.dropna(subset=["espn_id"]).drop_duplicates("espn_id").set_index("espn_id").gsis_id])
        m = m[~m.index.duplicated()]
        e = e.assign(gsis_id=e.espn_id.map(m)).dropna(subset=["gsis_id"])
        e["position"] = e.gsis_id.map(pos)
        out = out.merge(_rank(e[["gsis_id", "position", "espn_proj"]], "espn_proj"), on="gsis_id", how="left")
    except Exception as e:
        log(f"market: ESPN projections skipped: {e}")

    try:   # FantasyPros: the latest weekly snapshot, if it was taken Tuesday-Sunday of this week
        reg = sched[(sched.season == season) & (sched.week == week) & (sched.game_type == "REG")]
        sunday = pd.to_datetime(reg.gameday.mode().iat[0])
        f = nfl.load_ff_rankings("all").to_pandas()
        f = f[f.page_type.isin([f"weekly-{p.lower()}" for p in SKILL])]
        f["scrape_date"] = pd.to_datetime(f.scrape_date)
        dates = f.scrape_date[(f.scrape_date >= sunday - pd.Timedelta(days=5)) & (f.scrape_date <= sunday)]
        if len(dates):
            snap = dates.max()
            f = f[f.scrape_date == snap]
            by_id = ids.dropna(subset=["fantasypros_id"]).drop_duplicates("fantasypros_id").set_index("fantasypros_id").gsis_id
            by_name = ids.dropna(subset=["merge_name"]).drop_duplicates(["merge_name", "position"])
            by_name = pd.Series(by_name.gsis_id.values, index=by_name.merge_name + "|" + by_name.position)
            key = f.mergename.astype("string").str.lower().str.replace(r"[^a-z ]", "", regex=True).str.strip() + "|" + f.pos
            f = f.assign(gsis_id=f.id.astype("string").map(by_id).fillna(key.map(by_name))).dropna(subset=["gsis_id"])
            f = f.drop_duplicates("gsis_id").rename(columns={"best": "ecr_best", "worst": "ecr_worst"})[["gsis_id", "ecr", "ecr_best", "ecr_worst"]]
            out = out.merge(f, on="gsis_id", how="left")
            # a snapshot taken after a team's game wasn't available before kickoff (Friday snapshot, Thursday game)
            g = pd.concat([reg.assign(team=reg.home_team), reg.assign(team=reg.away_team)])
            game_date = pd.to_datetime(g.drop_duplicates("team").set_index("team").gameday)
            late = out.team.map(game_date) < snap
            out.loc[late.fillna(False), ["ecr", "ecr_best", "ecr_worst"]] = np.nan
        else:
            log("market: no FantasyPros snapshot for this week yet (they arrive Thursday or Friday)")
    except Exception as e:
        log(f"market: FantasyPros consensus skipped: {e}")

    for c in COLS:
        if c not in out:
            out[c] = np.nan
    log("market: cards with " + ", ".join(f"{c} {int(out[c].notna().sum())}" for c in ("slp_proj", "espn_proj", "ecr")) + f" of {len(out)}")
    return out
