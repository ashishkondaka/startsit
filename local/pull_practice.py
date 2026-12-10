"""Daily practice reports for the v4 card: raw_practice.parquet, one row per player and week.

nflverse's injury file keeps only each week's final report (its last practice level), so the day-by-day
practice history comes from the official NFL.com report, fetched one league week at a time (Firecrawl's
nfl-com provider, sports-league-data/injury_report) and saved as JSON, one file per week:

    python pull_practice.py practice_json/          reads every *.json in the folder, writes raw_practice.parquet

A file is either the provider's reply for one week ({"reports": [...]}) or a list of such replies. Rows:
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
    """Flatten one provider reply into rows."""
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
    # a week fetched twice: keep the reply that reaches furthest into the week
    return (d.sort_values("report_date", na_position="first")
             .drop_duplicates(["season", "week", "gsis_id"], keep="last").reset_index(drop=True))


def practice_days(cell):
    """practice_json text -> list of day dicts ([] when missing)."""
    return json.loads(cell) if isinstance(cell, str) and cell else []


if __name__ == "__main__":
    d = load(sys.argv[1] if len(sys.argv) > 1 else "practice_json")
    d.to_parquet(OUT_FILE, index=False)
    print(f"{OUT_FILE}: {len(d)} player-weeks, {d[['season', 'week']].drop_duplicates().shape[0]} weeks, "
          f"seasons {sorted(d.season.unique().tolist())}")
