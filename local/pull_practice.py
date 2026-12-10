"""Daily practice reports for the v4 card: raw_practice.parquet, one row per player and week.

nflverse's injury file keeps only each week's final report (its last practice level), so the day-by-day
practice history comes from the official NFL.com report, fetched one league week at a time (Firecrawl's
nfl-com provider, sports-league-data/injury_report) and saved as JSON, one file per week:

    python pull_practice.py practice_json/          reads every *.json in the folder, writes raw_practice.parquet

Fetch straight from Firecrawl's API (no chat in between), saving each week so later runs reuse it:

    FIRECRAWL_API_KEY=fc-... python pull_practice.py --fetch     fetches every missing week 2019-2026, then converts

Each league week costs about 5 Firecrawl credits; weeks already in practice_json/ are skipped, so a later run
only pays for new weeks. The current season's newest week is never saved, because its report isn't final yet.
The key can also go in config.env as FIRECRAWL_API_KEY=... (that file is not committed).

A file is either the provider's reply for one week ({"reports": [...]}) or a list of such replies. Rows:
season, week, gsis_id, team, injury_status (Out/Doubtful/Questionable or None), practice_json (the week's
practice days, oldest first, as JSON text: [{"date": "YYYY-MM-DD", "status": "FULL"|"LIMITED"|"DIDNOT"}]).
build.py merges it when the file exists and adds the v4 card text; without it, v4 cards are not built.
"""
import json, os, re, sys, time, urllib.error, urllib.request, uuid
from datetime import date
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


API = "https://api.firecrawl.dev/v2/scrape"
FIRST_SEASON = 2019


def api_key():
    key = os.environ.get("FIRECRAWL_API_KEY")
    if not key and Path("config.env").exists():
        m = re.search(r'(?m)^\s*FIRECRAWL_API_KEY\s*=\s*"?([^"\s]+)', Path("config.env").read_text())
        key = m and m.group(1)
    if not key:
        sys.exit("No Firecrawl API key: set FIRECRAWL_API_KEY in the environment or in config.env")
    return key


def fetch_week(key, season, week):
    """One league-wide weekly report from the nfl-com provider (about 5 credits)."""
    body = {"alexandria": {"provider": "nfl-com", "capability": "sports-league-data/injury_report",
                           "options": {"season": season, "season_type": "REG", "week": week}}}
    req_id = str(uuid.uuid4())                         # same id on a retry, so a retried call isn't billed twice
    for attempt in range(4):
        req = urllib.request.Request(API, data=json.dumps(body).encode(), method="POST", headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json", "x-request-id": req_id})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                js = json.loads(r.read())
            res = (js.get("data") or {}).get("alexandria") or []
            if not res or res[0].get("error") or "data" not in res[0]:
                raise RuntimeError(f"{season} week {week}: provider error {json.dumps(res[0] if res else js)[:300]}")
            return res[0]["data"]
        except urllib.error.HTTPError as e:
            if e.code in (401, 402, 403):
                sys.exit(f"Firecrawl refused the key or has no credits left (HTTP {e.code}): {e.read()[:300]!r}")
            if attempt == 3:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
        time.sleep(5 * (attempt + 1))


def fetch_all(folder, first=FIRST_SEASON, last=None):
    """Fetch every missing week from `first` to `last` (default: this season) into folder/<season>_w<week>.json."""
    key, folder = api_key(), Path(folder)
    folder.mkdir(exist_ok=True)
    today = date.today()
    last = last or (today.year if today.month >= 9 else today.year - 1)
    spent = 0
    for season in range(first, last + 1):
        weeks, week = None, 1
        while True:
            f = folder / f"{season}_w{week:02d}.json"
            if f.exists():
                reply = json.loads(f.read_text())
            else:
                reply = fetch_week(key, season, week)
                spent += 1
                avail = reply.get("weeks_available") or []
                # the newest week of the current season is still in progress: use it for weeks_available only
                if not (season == last and avail and week >= max(avail)) and reply.get("reports"):
                    f.write_text(json.dumps(reply))
                time.sleep(1)
            weeks = weeks or sorted(reply.get("weeks_available") or [])
            later = [w for w in weeks if w > week]
            if not later:
                break
            week = later[0]
        print(f"{season}: weeks {weeks[0] if weeks else '-'}-{weeks[-1] if weeks else '-'} ({spent} calls so far)", flush=True)
    print(f"fetched {spent} weeks, about {spent * 5} Firecrawl credits")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    folder = args[0] if args else "practice_json"
    if "--fetch" in sys.argv:
        fetch_all(folder)
    d = load(folder)
    d.to_parquet(OUT_FILE, index=False)
    print(f"{OUT_FILE}: {len(d)} player-weeks, {d[['season', 'week']].drop_duplicates().shape[0]} weeks, "
          f"seasons {sorted(d.season.unique().tolist())}")
