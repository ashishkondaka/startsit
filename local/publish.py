"""Score every player ahead of time for the hosted website.

    bash startsit.sh publish            score this week and next, save web/hosted/data/scores.json, deploy the site

The hosted site (web/hosted, on Vercel) has no model of its own: it reads this file and fills lineups from it.
So the heavy work (NFL data, gradient boosting, and your fine-tuned model when Unsloth is serving) stays here.
"""
import argparse, json, math, os, subprocess, sys, time
from datetime import timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import nflreadpy as nfl

import live
import gbm

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "web" / "hosted" / "data" / "scores.json"
FANTASY_POS = {"QB", "RB", "WR", "TE", "K", "DEF"}


def num(x, digits=3):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else round(x, digits)


def why_unscored(row, week):
    """Why a skill player got no P(START): the same checks live.make_cards applies."""
    if pd.isna(row.opp):
        return "Bye week"
    if row.report_status in live.OUT_STATUSES:
        return {"Out": "Ruled out", "IR": "On injured reserve", "PUP": "On the PUP list", "Sus": "Suspended"}.get(row.report_status, str(row.report_status))
    if pd.isna(row.l4_ppg) and week > 1 and pd.isna(row.prev_szn_ppg):
        return "No NFL games yet"
    return ""


def kickoffs(season, week):
    """team -> kickoff time (seconds since 1970, UTC); the site locks players by comparing this with the clock."""
    s = live.pd_(nfl.load_schedules([season]))
    s = s[(s.season == season) & (s.week == week) & (s.game_type == "REG")]
    kick = pd.to_datetime(s.gameday + " " + s.gametime.fillna("13:00")).dt.tz_localize(ZoneInfo("America/New_York"))
    out = {}
    for home, away, k in zip(s.home_team, s.away_team, kick):
        out[home] = out[away] = int(k.astimezone(timezone.utc).timestamp())
    return out


def llm_available(model, url):
    try:
        from decision_api import decide
        return decide
    except Exception:  # noqa: BLE001
        return None


def score_week(week, ranker, model, url):
    cand, season, wk = live.build_candidates(week=week)
    cand = cand.dropna(subset=["sleeper_id"]).drop_duplicates("sleeper_id").reset_index(drop=True)
    cards, _ = live.make_cards(cand, wk)
    if cards.empty:
        return season, wk, None
    cards = cards.copy()
    cards["p_gbm"] = gbm.score(cards)
    cards["p_llm"], cards["tier"] = float("nan"), float("nan")

    if ranker in ("llm", "blend"):
        try:
            from decision_api import decide
            t0 = time.time()
            for i, x in enumerate(cards.itertuples(), 1):
                p, tier, _ = decide(x.state, model=model, url=url)
                cards.loc[x.Index, ["p_llm", "tier"]] = [p, tier if tier is not None else float("nan")]
                if i == 1 or i % 25 == 0 or i == len(cards):
                    per = (time.time() - t0) / i
                    print(f"  week {wk}: fine-tuned model {i}/{len(cards)}  (about {per * (len(cards) - i) / 60:.0f} min left)", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            print(f"  week {wk}: fine-tuned model unavailable ({e}); using gradient boosting alone", file=sys.stderr)
            cards["p_llm"], cards["tier"] = float("nan"), float("nan")
            ranker = "gbm"
    cards["p"] = {"gbm": cards.p_gbm, "llm": cards.p_llm, "blend": (cards.p_gbm + cards.p_llm) / 2}[ranker]

    # same test the local site applies before offering someone as a free agent
    fa_ok = (cards.l4_ppg.notna() | ((wk == 1) & cards.prev_szn_ppg.notna())) & \
            (cards.weeks_since_game.isna() | (cards.weeks_since_game <= 4))
    players = {}
    for x, ok in zip(cards.itertuples(), fa_ok):
        players[str(x.sleeper_id)] = {
            "id": str(x.sleeper_id), "name": x.full_name, "pos": x.position, "team": x.team,
            "opp": ("vs " if x.is_home else "@ ") + str(x.opp),
            "injury": x.report_status if isinstance(x.report_status, str) else "",
            "l4": num(x.l4_ppg, 1), "p": num(x.p), "p_gbm": num(x.p_gbm), "p_llm": num(x.p_llm), "tier": num(x.tier, 2),
            "fa_ok": bool(ok)}
    unscored = {}
    for row in cand.itertuples():
        pid = str(row.sleeper_id)
        if pid not in players:
            unscored[pid] = {"team": row.team if isinstance(row.team, str) else "", "note": why_unscored(row, wk),
                             "injury": row.report_status if isinstance(row.report_status, str) else ""}
    return season, wk, {"ranker": ranker, "players": players, "unscored": unscored, "kick": kickoffs(season, wk)}


def slim_players():
    """Names for everyone a fantasy roster can hold, so the site can show kickers, defenses and inactive players."""
    raw = live.get_json(f"{live.SLEEPER}/players/nfl")
    out = {}
    for pid, p in raw.items():
        pos = p.get("position") or ""
        if pos not in FANTASY_POS or not (p.get("team") or p.get("active")):
            continue
        name = p.get("full_name") or " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x)
        out[str(pid)] = [name or str(pid), pos, p.get("team") or "", p.get("injury_status") or ""]
    return out


def upload():
    """Rebuild the folder Vercel serves (page files + scores.json) and deploy it. Needs `vercel login` once."""
    subprocess.run(["bash", str(ROOT / "web" / "hosted" / "build.sh")], check=True, stdout=subprocess.DEVNULL)
    r = subprocess.run(["vercel", "deploy", "--prod", "--yes"], cwd=ROOT / "deploy" / "vercel", capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("Couldn't deploy to Vercel:\n" + (r.stderr or r.stdout).strip()[-600:] +
                 "\nIf it says you aren't logged in, run:  vercel login")
    return (r.stdout.strip().splitlines() or ["(deployed)"])[-1]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ranker", default=os.environ.get("RANKER", "blend"), choices=["gbm", "llm", "blend"])
    ap.add_argument("--model", default=os.environ.get("MODEL", "default"))
    ap.add_argument("--no-upload", action="store_true", help="only write the file, don't deploy")
    args = ap.parse_args()
    url = os.environ.get("UNSLOTH_URL", "http://localhost:8888/v1/systemone")

    weeks = {}
    season, wk, snap = score_week(None, args.ranker, args.model, url)
    if snap:
        weeks[str(wk)] = snap
    if wk < 18:
        _, wk2, snap2 = score_week(wk + 1, args.ranker, args.model, url)
        if snap2:
            weeks[str(wk2)] = snap2
    if not weeks:
        sys.exit("Nothing to score (season over?).")

    data = {"season": int(season), "current_week": int(wk), "generated_at": int(time.time()),
            "weeks": weeks, "names": slim_players()}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, allow_nan=False, separators=(",", ":")))
    for w, s in weeks.items():
        print(f"Week {w}: {len(s['players'])} players scored by {s['ranker']}")
    print(f"Wrote {OUT} ({OUT.stat().st_size // 1024} KB)")
    if not args.no_upload:
        print("Deployed:", upload())


if __name__ == "__main__":
    main()
