"""Download the inputs for features2.py: depth charts and kickoff weather (run after pull.py).

  raw_depth_weekly.parquet   nflverse depth charts 2019-2024 (one per game week)
  raw_depth_daily.parquet    nflverse depth charts 2025 on (dated snapshots)
  raw_weather.parquet        weather at kickoff for every regular-season game played so far (Open-Meteo).
                             Kept between runs: only games without weather yet, or from the last 10 days, are fetched.
"""
import os
from datetime import datetime, timedelta, timezone

import nflreadpy as nfl
import pandas as pd
import polars as pl

import features2 as f2

S = list(range(2019, 2027))

nfl.load_depth_charts([y for y in S if y < 2025]).write_parquet("raw_depth_weekly.parquet")
nfl.load_depth_charts([y for y in S if y >= 2025]).write_parquet("raw_depth_daily.parquet")
print("depth charts saved")

sched = pl.read_parquet("raw_sched.parquet").to_pandas()
now = datetime.now(timezone.utc)
kick = f2.kickoffs(sched).drop_duplicates("game_id").set_index("game_id").kick
played = sched[(sched.game_type == "REG") & sched.game_id.map(kick).le(now)]
old = pd.read_parquet("raw_weather.parquet") if os.path.exists("raw_weather.parquet") else pd.DataFrame()
if len(old):
    recent = old.game_id.map(kick) > now - timedelta(days=10)          # refresh: archive replaces forecast data
    keep = old[~recent & (old.outdoor.eq(0) | old.wind_mph.notna() | old.game_id.map(
        played.set_index("game_id").location).eq("Neutral"))]
else:
    keep = old
todo = played[~played.game_id.isin(keep.game_id)] if len(keep) else played
print(f"weather: {len(keep)} games cached, fetching {len(todo)}")
new = f2.game_weather(todo, now=now, verbose=True) if len(todo) else pd.DataFrame()
pd.concat([keep, new]).drop_duplicates("game_id", keep="last").to_parquet("raw_weather.parquet")
print("weather saved")
