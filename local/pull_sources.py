"""Download the outside opinions v3 learns from (run after pull.py; everything is free and needs no account).

  raw_sleeper_proj.parquet   Sleeper's weekly projected PPR points, 2019 on (api.sleeper.com, the numbers the website shows)
  raw_espn_proj.parquet      ESPN's weekly projected PPR points, 2019 on (ESPN's fantasy API, one call per season)
  raw_fp_ecr.parquet         FantasyPros expert consensus rankings, one snapshot a week since Oct 2020
                             (DynastyProcess archive, through nflverse). The Fantasy Footballers are among the
                             ranked experts, so their calls are inside this consensus; they publish no archive of their own.
  raw_ffids.parquet          player-id crosswalk (gsis, Sleeper, ESPN, FantasyPros)

Finished seasons are kept between runs; only the current season is fetched again.
"""
import json, os, ssl, sys, time, urllib.request

import certifi
import nflreadpy as nfl
import pandas as pd
import polars as pl

S = list(range(2019, 2027))
NOW = S[-1]
SKILL = ["QB", "RB", "WR", "TE"]
CTX = ssl.create_default_context(cafile=certifi.where())


def get(url, headers=None, tries=3):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (startsit)", **(headers or {})})
            with urllib.request.urlopen(req, timeout=90, context=CTX) as r:
                return json.load(r)
        except Exception as e:
            if k == tries - 1:
                raise
            time.sleep(3 * (k + 1))


def keep_old(path, cols):
    """Rows for finished seasons from the last run."""
    if os.path.exists(path):
        old = pd.read_parquet(path)
        return old[old.season < NOW], set(old[old.season < NOW].season)
    return pd.DataFrame(columns=cols), set()


def sleeper():
    path = "raw_sleeper_proj.parquet"
    old, have = keep_old(path, ["season", "week", "sleeper_id", "slp_proj"])
    rows = []
    for season in S:
        if season in have:
            continue
        n0 = len(rows)
        for week in range(1, 19):
            q = "&".join(f"position[]={p}" for p in SKILL)
            try:
                data = get(f"https://api.sleeper.com/projections/nfl/{season}/{week}?season_type=regular&{q}")
            except Exception as e:
                print(f"  sleeper {season} week {week}: {e}"); continue
            for p in data or []:
                pts = (p.get("stats") or {}).get("pts_ppr")
                if pts is not None:
                    rows.append({"season": season, "week": week, "sleeper_id": str(p["player_id"]), "slp_proj": float(pts)})
            time.sleep(0.3)
        print(f"  sleeper {season}: {len(rows) - n0} player-weeks")
    out = pd.concat([old, pd.DataFrame(rows)], ignore_index=True)
    out.to_parquet(path); print("sleeper projections saved", out.shape)


def espn():
    path = "raw_espn_proj.parquet"
    old, have = keep_old(path, ["season", "week", "espn_id", "espn_proj"])
    rows = []
    flt = json.dumps({"players": {"limit": 3000, "filterSlotIds": {"value": [0, 2, 4, 6]},
                                  "sortPercOwned": {"sortPriority": 1, "sortAsc": False}}})
    for season in S:
        if season in have:
            continue
        url = (f"https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{season}/segments/0/leaguedefaults/3"
               f"?scoringPeriodId=1&view=kona_player_info")
        try:
            data = get(url, {"X-Fantasy-Filter": flt, "Accept": "application/json"})
        except Exception as e:
            print(f"  espn {season}: {e}"); continue
        n0 = len(rows)
        for p in data.get("players", []):
            pl_ = p.get("player") or {}
            for s in pl_.get("stats") or []:
                # statSourceId 1 = projection, statSplitTypeId 1 = a single week; leaguedefaults/3 scores PPR
                if s.get("statSourceId") == 1 and s.get("statSplitTypeId") == 1 and s.get("seasonId") == season \
                        and 1 <= s.get("scoringPeriodId", 0) <= 18 and s.get("appliedTotal") is not None:
                    rows.append({"season": season, "week": int(s["scoringPeriodId"]), "espn_id": str(pl_["id"]),
                                 "espn_proj": float(s["appliedTotal"])})
        print(f"  espn {season}: {len(data.get('players', []))} players, {len(rows) - n0} player-weeks")
        time.sleep(1)
    out = pd.concat([old, pd.DataFrame(rows)], ignore_index=True)
    out.to_parquet(path); print("espn projections saved", out.shape)


def fantasypros():
    d = nfl.load_ff_rankings("all").to_pandas()
    d = d[d.page_type.isin([f"weekly-{p.lower()}" for p in SKILL])]
    d = d[["id", "player", "mergename", "pos", "team", "ecr", "sd", "best", "worst", "scrape_date"]].rename(columns={"id": "fantasypros_id"})
    d["fantasypros_id"] = d.fantasypros_id.astype("string")
    d["scrape_date"] = pd.to_datetime(d.scrape_date)
    d.to_parquet("raw_fp_ecr.parquet")
    print("fantasypros consensus saved", d.shape, "snapshots", d.scrape_date.nunique(), "from", d.scrape_date.min().date(), "to", d.scrape_date.max().date())
    ids = nfl.load_ff_playerids().to_pandas()
    ids = ids[["gsis_id", "sleeper_id", "espn_id", "fantasypros_id", "merge_name", "position"]]
    for c in ("sleeper_id", "espn_id", "fantasypros_id"):
        ids[c] = ids[c].astype("string").str.replace(r"\.0$", "", regex=True)
    ids.to_parquet("raw_ffids.parquet"); print("player ids saved", ids.shape)


if __name__ == "__main__":
    for step in (fantasypros, sleeper, espn):
        try:
            step()
        except Exception as e:   # one source being down shouldn't lose the others; build.py reports coverage
            print(f"{step.__name__} FAILED: {e}", file=sys.stderr)
