"""Daily practice reports for the v4 card: raw_practice.parquet, one row per player and week.

nflverse's injury file keeps only each week's final report (its last practice level), so the v4 card needs the
day-by-day practice history from somewhere else. This script converts saved weekly reports into the file
build.py reads; it does not download anything and needs no API key:

    python pull_practice.py practice_json/          reads every *.json in the folder, writes raw_practice.parquet

What it needs: practice_json/ with one JSON file per league week, in the shape of NFL.com's weekly injury report
(below). No complete public source of daily practice levels for 2019-2025 was found: NFL.com's past-week pages
and nflverse keep only each week's last practice. From 2026 week 14 on, every evening rebuild of the cloud job
saves each day's level to Supabase's practice_log table; reading that table here is the next step for v4 and
is not built yet.

A file is either one week's report ({"reports": [...]}) or a list of them. Rows:
season, week, gsis_id, team, injury_status (Out/Doubtful/Questionable or None), practice_json (the week's
practice days, oldest first, as JSON text: [{"date": "YYYY-MM-DD", "status": "FULL"|"LIMITED"|"DIDNOT"}]).
build.py merges it when the file exists and adds the v4 card text; without it, v4 cards are not built.
"""
import json, sys
from pathlib import Path

import pandas as pd

STATUS = {"OUT": "Out", "DOUBTFUL": "Doubtful", "QUESTIONABLE": "Questionable"}
OUT_FILE = "raw_practice.parquet"


def rows_of(reply):
    """Flatten one week's report into rows."""
    out = []
    for r in reply.get("reports") or []:
        p, t = r.get("player") or {}, r.get("team") or {}
        if not p.get("gsis_id") or r.get("season_type", "REG") != "REG":
            continue
        days = sorted(({"date": d["date"], "status": d["status"]} for d in r.get("practice_days") or []
                       if d.get("date") and d.get("status")), key=lambda d: d["date"])
        out.append({"season": int(r["season"]), "week": int(r["week"]), "gsis_id": p["gsis_id"],
                    "team": t.get("abbreviation"), "injury_status": STATUS.get((r.get("injury_status") or "").upper()),
                    "practice_json": json.dumps(days), "report_date": r.get("report_date")})
    return out


def load(folder):
    rows = []
    for f in sorted(Path(folder).glob("*.json")):
        js = json.loads(f.read_text())
        for reply in (js if isinstance(js, list) else [js]):
            rows += rows_of(reply.get("data", reply) if isinstance(reply, dict) else {})
    d = pd.DataFrame(rows, columns=["season", "week", "gsis_id", "team", "injury_status", "practice_json", "report_date"])
    # a week saved twice: keep the report that reaches furthest into the week
    return (d.sort_values("report_date", na_position="first")
             .drop_duplicates(["season", "week", "gsis_id"], keep="last").reset_index(drop=True))


def practice_days(cell):
    """practice_json text -> list of day dicts ([] when missing)."""
    return json.loads(cell) if isinstance(cell, str) and cell else []


if __name__ == "__main__":
    if "--fetch" in sys.argv:
        sys.exit("--fetch was removed: this script no longer downloads reports. Put saved weekly reports in "
                 "practice_json/ and run it again (see the note at the top of this file).")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    folder = Path(args[0] if args else "practice_json")
    if not folder.is_dir() or not any(folder.glob("*.json")):
        sys.exit(f"No weekly reports in {folder}/: this script needs saved NFL.com weekly injury reports as JSON "
                 "(see the note at the top of this file). Nothing written, so v4 cards stay off.")
    d = load(folder)
    if d.empty:
        sys.exit(f"The files in {folder}/ hold no regular-season report rows. Nothing written.")
    d.to_parquet(OUT_FILE, index=False)
    print(f"{OUT_FILE}: {len(d)} player-weeks, {d[['season', 'week']].drop_duplicates().shape[0]} weeks, "
          f"seasons {sorted(d.season.unique().tolist())}")
