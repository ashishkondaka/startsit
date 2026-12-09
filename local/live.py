"""Live weekly start/sit calls from your local Decision API.

Builds a player card for the upcoming week in exactly the format the model was trained on,
using the freshest data available:
  - form, usage and opponent defense: nflverse stats through last week
  - spread and implied total: nflverse schedule lines for this week
  - injury status and practice: the NFL injury report if nflverse has this week's,
    otherwise Sleeper's live injury feed
Then asks the model START or SIT for each player.

Examples:
    python3 live.py --league 1234567890 --user ashishkondaka --model "clef-ft:..."   # your Sleeper team
    python3 live.py --all --model "clef-ft:..."                                        # every relevant player
    python3 live.py --league 1234567890 --user ashishkondaka --dry-run                 # just print the cards
"""
import argparse, functools, json, os, ssl, sys, urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import certifi
import nflreadpy as nfl

from cardtext import make_text
from extra import EXTRA, add_to_stats
import features2 as f2

SKILL = ["QB", "RB", "WR", "TE"]
MIN_PPG = {"QB": 12.0, "RB": 7.0, "WR": 7.0, "TE": 5.5}
USAGE = ["targets", "carries", "attempts", "target_share", "air_yards_share", "offense_pct", "rushing_yards", "passing_yards"] + EXTRA + ["adj_ppr"]
SSL_CTX = ssl.create_default_context(cafile=certifi.where())  # python.org Python on macOS ships without root certs
SLEEPER = os.environ.get("SLEEPER_API", "https://api.sleeper.app/v1")
OUT_STATUSES = {"Out", "IR", "PUP", "Sus", "NA", "COV"}
STARTERS = {"QB": 12, "RB": 24, "WR": 24, "TE": 12}  # 12-team starter counts, for --all
DEFAULT_SLOTS = ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX"]
# Sleeper slot -> positions that can fill it. Slots not listed (K, DEF, BN, IR, TAXI, IDP) are ignored.
SLOT_ELIGIBLE = {"QB": {"QB"}, "RB": {"RB"}, "WR": {"WR"}, "TE": {"TE"},
                 "WRRB_FLEX": {"WR", "RB"}, "REC_FLEX": {"WR", "TE"},
                 "FLEX": {"RB", "WR", "TE"}, "SUPER_FLEX": {"QB", "RB", "WR", "TE"}}


def lineup_slots(slots):
    """Lineup slots this model can fill, most restrictive first, so flex spots go to whoever is left."""
    order = list(SLOT_ELIGIBLE)
    return sorted((s for s in slots if s in SLOT_ELIGIBLE), key=order.index)


def fill_lineup(df, slots):
    """Give each slot the eligible player with the highest P(START) still on the bench."""
    df = df.sort_values("P(START)", ascending=False).copy()
    df["slot"], df["call"] = "", "SIT"
    for s in lineup_slots(slots):
        free = df[(df.slot == "") & df.pos.isin(SLOT_ELIGIBLE[s])]
        if len(free):
            i = free.index[0]
            df.loc[i, ["slot", "call"]] = [s, "START"]
    order = {s: k for k, s in enumerate(lineup_slots(slots))}
    df["_o"] = [order.get(s, 99) for s in df.slot]
    df = df.sort_values(["_o", "P(START)"], ascending=[True, False]).drop(columns="_o")
    cols = ["call", "slot"] + [c for c in df.columns if c not in ("call", "slot")]
    return df[cols]


def pd_(x):
    return x.to_pandas()


def get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "startsit"}), timeout=60, context=SSL_CTX) as r:
        return json.load(r)


def current_week(sched, season):
    reg = sched[(sched.season == season) & (sched.game_type == "REG")]
    open_weeks = reg[reg.home_score.isna()].week
    return int(open_weeks.min()) if len(open_weeks) else int(reg.week.max())


def player_form(stats, snaps, players, season, week, ffopp, pbp):
    st = stats[(stats.season_type == "REG") & stats.position.isin(SKILL)].copy()
    st = st.rename(columns={"player_id": "gsis_id"})
    st["ppr"] = st.fantasy_points_ppr.fillna(0)
    pfr2gsis = players.dropna(subset=["pfr_id", "gsis_id"]).drop_duplicates("pfr_id").set_index("pfr_id").gsis_id
    sn = snaps[snaps.game_type == "REG"].copy()
    sn["gsis_id"] = sn.pfr_player_id.map(pfr2gsis)
    sn = sn.dropna(subset=["gsis_id"]).groupby(["gsis_id", "season", "week"], as_index=False).offense_pct.max()
    st = st.merge(sn, on=["gsis_id", "season", "week"], how="left")
    st["season"] = st.season.astype("int64"); st["week"] = st.week.astype("int64")
    st = add_to_stats(st, ffopp, pbp)  # same opportunity features as training (extra.py)
    st = f2.add_adjusted_points(st)    # same opponent adjustment as training (features2.py)

    prev = st[st.season == season - 1].groupby("gsis_id").ppr.mean().rename("prev_szn_ppg")
    cur = st[(st.season == season) & (st.week < week)].sort_values(["gsis_id", "week"])
    g = cur.groupby("gsis_id")
    form = pd.DataFrame({
        "l4_ppg": g.ppr.apply(lambda s: s.tail(4).mean()),
        "last_ppr": g.ppr.last(),
        "szn_ppg": g.ppr.mean(),
        "games_prior": g.size(),
        "form_week": g.week.max(),
        "name_stats": g.player_display_name.last(),
        "pos_stats": g.position.last(),
        "team_stats": g.team.last(),
    })
    for c in USAGE:
        form[f"l3_{c}"] = g[c].apply(lambda s: s.tail(3).mean())
    for c in f2.TREND:  # season to date and last game, as build.py rolls them
        form[f"szn_{c}"] = g[c].mean()
        form[f"l1_{c}"] = g[c].apply(lambda s: s.iloc[-1])
    form = form.join(prev, how="outer")
    return form, st


def defense_vs_pos(st, season, week):
    a = st[(st.season == season) & (st.week < week)]
    a = a.groupby(["week", "opponent_team", "position"], as_index=False).ppr.sum()
    a = a.groupby(["opponent_team", "position"], as_index=False).ppr.mean().rename(columns={"ppr": "allowed_std", "opponent_team": "opp"})
    a["n_def"] = a.groupby("position").opp.transform("size")
    a["dvp_rank"] = a.groupby("position").allowed_std.rank(ascending=False, method="min")
    return a[a.n_def >= 20]


def week_games(sched, season, week):
    s = sched[(sched.season == season) & (sched.week == week) & (sched.game_type == "REG")]
    home = s.assign(team=s.home_team, opp=s.away_team, is_home=True, team_spread=s.spread_line,
                    implied=(s.total_line + s.spread_line) / 2)
    away = s.assign(team=s.away_team, opp=s.home_team, is_home=False, team_spread=-s.spread_line,
                    implied=(s.total_line - s.spread_line) / 2)
    g = pd.concat([home, away])
    kick = pd.to_datetime(g.gameday + " " + g.gametime.fillna("13:00")).dt.tz_localize(ZoneInfo("America/New_York"))
    g["kicked_off"] = kick <= datetime.now(timezone.utc)
    return g[["team", "opp", "is_home", "team_spread", "implied", "total_line", "kicked_off"]]


def my_leagues(username, season, only_league=None):
    user = get_json(f"{SLEEPER}/user/{username}")
    if not user or not user.get("user_id"):
        sys.exit(f"No Sleeper account named '{username}'. Check the username in the Sleeper app (Profile).")
    uid = user["user_id"]
    leagues = get_json(f"{SLEEPER}/user/{uid}/leagues/nfl/{season}") or []
    if only_league:
        leagues = [l for l in leagues if str(l["league_id"]) == str(only_league)]
    if not leagues:
        sys.exit(f"No {season} Sleeper leagues found for '{username}'.")
    return uid, leagues


@functools.lru_cache(maxsize=1)
def sleeper_injuries():
    """Live injury designations from Sleeper, keyed by Sleeper player id (cached per run)."""
    sp = get_json(f"{SLEEPER}/players/nfl")
    rows = []
    for pid, p in sp.items():
        if p.get("position") not in SKILL:
            continue
        prac = (p.get("practice_participation") or "").lower()
        prac = ("Did Not Participate In Practice" if ("dnp" in prac or "did not" in prac) else
                "Limited Participation in Practice" if ("limit" in prac or prac == "lp") else
                "Full Participation in Practice" if ("full" in prac or prac == "fp") else None)
        rows.append({"sleeper_id": str(pid), "report_status": p.get("injury_status"),
                     "report_primary_injury": p.get("injury_body_part"), "practice_status": prac,
                     "sleeper_team": p.get("team"), "sleeper_name": p.get("full_name"),
                     "gsis_from_sleeper": (p.get("gsis_id") or "").strip() or None})
    return pd.DataFrame(rows)


def build_candidates(season=None, week=None, injuries="auto"):
    """Every active skill player for the week, with all the inputs the cards and gradient boosting need.
    Returns (cand, season, week). Shared by the command line (main) and the web app (web/server.py)."""
    season = season or nfl.get_current_season()
    sched = pd_(nfl.load_schedules([season]))
    sched["home_team"] = sched.home_team.replace({"OAK": "LV"}); sched["away_team"] = sched.away_team.replace({"OAK": "LV"})
    week = week or current_week(sched, season)
    print(f"Building cards for {season} Week {week}...", file=sys.stderr)

    stats = pd_(nfl.load_player_stats([season - 1, season]))
    snaps = pd_(nfl.load_snap_counts([season]))
    players = pd_(nfl.load_players())
    ros = pd_(nfl.load_rosters_weekly([season]))
    ffopp = pd_(nfl.load_ff_opportunity([season]))
    pbp = pd_(nfl.load_pbp([season]))
    form, st = player_form(stats, snaps, players, season, week, ffopp, pbp)
    dvp = defense_vs_pos(st, season, week)
    games = week_games(sched, season, week)

    # who is on which team, as of the latest roster snapshot up to this week
    r = ros[(ros.game_type == "REG") & ros.position.isin(SKILL) & (ros.week <= week)].dropna(subset=["gsis_id"])
    r = r.sort_values("week").drop_duplicates("gsis_id", keep="last")
    r = r[r.status.isin(["ACT", "INA"])]
    r["sleeper_id"] = r.sleeper_id.astype("string").str.replace(r"\.0$", "", regex=True)
    cand = r[["gsis_id", "sleeper_id", "full_name", "position", "team"]].merge(form, left_on="gsis_id", right_index=True, how="left")

    # injury report for this week
    inj = pd.DataFrame()
    if injuries in ("auto", "nflverse"):
        try:
            ij = pd_(nfl.load_injuries([season]))
            ij = ij[(ij.week == week) & (ij.game_type == "REG")]
            if len(ij):
                if "date_modified" in ij:
                    ij = ij.sort_values("date_modified")
                inj = (ij.drop_duplicates("gsis_id", keep="last")
                       [["gsis_id", "report_status", "report_primary_injury", "practice_status"]])
                print(f"Injury report: NFL official report for Week {week} ({len(inj)} players)", file=sys.stderr)
        except Exception as e:
            print(f"(nflverse injuries unavailable: {e})", file=sys.stderr)
    if inj.empty and injuries != "nflverse":
        si = sleeper_injuries()
        id_map = cand.dropna(subset=["sleeper_id"]).set_index("sleeper_id").gsis_id
        si["gsis_id"] = si.sleeper_id.map(id_map).fillna(si.gsis_from_sleeper)
        inj = si.dropna(subset=["gsis_id"])[["gsis_id", "report_status", "report_primary_injury", "practice_status"]]
        print("Injury report: Sleeper live feed (official report not in nflverse yet)", file=sys.stderr)
    if not inj.empty:
        cand = cand.merge(inj.drop_duplicates("gsis_id"), on="gsis_id", how="left")
    for c in ["report_status", "report_primary_injury", "practice_status"]:
        if c not in cand:
            cand[c] = None

    cand = cand.merge(games, on="team", how="left")
    cand = cand.merge(dvp, on=["opp", "position"], how="left")
    cand["season"], cand["week"] = season, week
    cand["weeks_since_game"] = week - cand.form_week

    # teammates ruled out/doubtful who mattered
    key_out = cand[cand.report_status.isin(["Out", "Doubtful"]) & (cand.l4_ppg >= 8)]
    news = (key_out.assign(txt=key_out.full_name + " (" + key_out.position + ", " + key_out.l4_ppg.round(1).astype(str)
                           + " PPR/g, " + key_out.report_status + ")")
            .groupby("team").txt.apply(lambda s: "; ".join(sorted(s))).rename("team_news"))
    cand = cand.merge(news, left_on="team", right_index=True, how="left")
    cand["team_news"] = [("; ".join(t for t in tn.split("; ") if not t.startswith(f"{fn} (")) if isinstance(tn, str) else None)
                         for tn, fn in zip(cand.team_news, cand.full_name)]

    # gradient-boosting-only inputs (features2.py, same as build.py; not on the cards)
    cand = f2.teammate_vacancy(cand, ["season", "week", "team"], out_statuses=f2.NEWS_OUT | OUT_STATUSES)
    import gbm
    used = set(f2.GROUPS) - set(gbm.DROP_GROUPS)  # skip downloads for groups the model leaves out
    kick = f2.kickoffs(sched)
    try:
        if "depth" not in used:
            raise LookupError("not used by the model")
        dc = pd_(nfl.load_depth_charts([season]))
        daily, weekly = (dc, None) if "dt" in dc.columns else (None, dc)
        depth = f2.depth_table(weekly, daily, kick[kick.week <= week])
        cand = cand.merge(depth, on=["season", "week", "team", "gsis_id", "position"], how="left")
    except LookupError:
        pass
    except Exception as e:  # noqa: BLE001
        print(f"(depth charts unavailable: {e}; gradient boosting runs without them)", file=sys.stderr)
    try:
        if "weather" not in used:
            raise LookupError("not used by the model")
        wx = f2.team_weather(sched, f2.game_weather(sched[sched.week == week]))
        cand = cand.merge(wx[wx.week == week], on=["season", "week", "team"], how="left")
    except LookupError:
        pass
    except Exception as e:  # noqa: BLE001
        print(f"(weather unavailable: {e}; gradient boosting runs without it)", file=sys.stderr)
    return cand, season, week


def make_cards(pick, week):
    """Player cards for everyone in pick who can play this week. Returns (cards, skipped), where skipped
    lists the players left out and why (bye, ruled out, no NFL games yet)."""
    skipped = []
    rows = []
    for _, x in pick.iterrows():
        if pd.isna(x.opp):
            skipped.append(f"{x.full_name} (bye)"); continue
        if x.report_status in OUT_STATUSES:
            skipped.append(f"{x.full_name} ({x.report_status})"); continue
        if pd.isna(x.l4_ppg) and week > 1 and pd.isna(x.prev_szn_ppg):
            skipped.append(f"{x.full_name} (no NFL games yet)"); continue
        rows.append(x)
    if not rows:
        return pd.DataFrame(), skipped
    cards = pd.DataFrame(rows)
    cards["state"] = [ "\n".join(l for l in make_text(x).split("\n") if not l.startswith("Decision:")) for _, x in cards.iterrows()]
    return cards, skipped


def _say_progress(i, n, name):
    print(f"  {i}/{n} {name}", file=sys.stderr)


def score_cards(cards, ranker="blend", model="default", progress=_say_progress):
    """P(START) from the gradient-boosting model, the Unsloth model, or the average of the two.
    Returns (p_all, p_gbm, p_llm, tiers); progress(i, n, name) is called after each Unsloth answer."""
    p_gbm = p_llm = None
    if ranker in ("gbm", "blend"):
        import gbm
        if not os.path.exists(gbm.MODEL_FILE):
            raise RuntimeError(f"No {gbm.MODEL_FILE} yet. Run:  bash startsit.sh rebuild")
        p_gbm = gbm.score(cards)
    tiers = [None] * len(cards)
    if ranker in ("llm", "blend"):
        from decision_api import decide
        p_llm = []
        for i, x in enumerate(cards.itertuples(), 1):
            p, tiers[i - 1], _ = decide(x.state, model=model)
            p_llm.append(p)
            progress(i, len(cards), x.full_name)
    p_all = (p_gbm if p_llm is None else np.asarray(p_llm) if p_gbm is None else (p_gbm + np.asarray(p_llm)) / 2)
    return p_all, p_gbm, p_llm, tiers


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=None)
    ap.add_argument("--week", type=int, default=None, help="default: the current NFL week")
    ap.add_argument("--league", help="only this Sleeper league id (default: all your leagues this season)")
    ap.add_argument("--user", help="your Sleeper username")
    ap.add_argument("--all", action="store_true", help="every fantasy-relevant player, not just your roster")
    ap.add_argument("--model", default="default")
    ap.add_argument("--ranker", choices=["gbm", "llm", "blend"], default="blend",
                    help="gbm: gradient boosting (no Unsloth needed); llm: your Unsloth model; blend: average of both")
    ap.add_argument("--dry-run", action="store_true", help="build and print cards without calling the model")
    ap.add_argument("--injuries", choices=["auto", "nflverse", "sleeper"], default="auto")
    ap.add_argument("--out", default=None)
    ap.add_argument("--save-cards", default=None, help="also save the card table with every model input (parquet)")
    args = ap.parse_args()
    if not args.all and not args.user:
        ap.error("give --user (your Sleeper username) for your team, or --all")

    cand, season, week = build_candidates(args.season, args.week, args.injuries)

    # which players to decide on
    league_info = {}  # league name -> (Sleeper roster_positions, your player ids there)
    if args.all:
        cand["form_ppg"] = cand.l4_ppg.fillna(cand.prev_szn_ppg)
        pick = cand[(cand.form_ppg >= cand.position.map(MIN_PPG)) & (cand.l4_ppg.notna() | (week == 1))
                    & (cand.weeks_since_game.isna() | (cand.weeks_since_game <= 4))]
    else:
        uid, leagues = my_leagues(args.user, season, args.league)
        owned = {}  # sleeper player id -> league names it's rostered in
        for lg in leagues:
            rosters = get_json(f"{SLEEPER}/league/{lg['league_id']}/rosters")
            mine = [r_ for r_ in rosters if r_.get("owner_id") == uid or uid in (r_.get("co_owners") or [])]
            for r_ in mine:
                for pid in r_.get("players") or []:
                    owned.setdefault(str(pid), []).append(lg["name"])
                name = lg["name"] if lg["name"] not in league_info else f"{lg['name']} ({lg['league_id']})"
                league_info[name] = (lg.get("roster_positions") or DEFAULT_SLOTS,
                                     {str(p) for p in r_.get("players") or []})
        if not owned:
            sys.exit("Found your account but no rostered players in: " + ", ".join(l["name"] for l in leagues))
        print("Leagues: " + ", ".join(l["name"] for l in leagues), file=sys.stderr)
        pick = cand[cand.sleeper_id.isin(owned)].copy()
        missing = set(owned) - set(pick.sleeper_id.dropna())
        if missing:
            sp = sleeper_injuries().set_index("sleeper_id")
            names = [f"{sp.sleeper_name.get(i, i)}" for i in missing if i in sp.index]
            if names:
                print("Not on an active NFL roster this week (IR, cut, etc.): " + ", ".join(sorted(names)), file=sys.stderr)
        multi = len(leagues) > 1
        pick["league"] = [", ".join(owned.get(i, [])) for i in pick.sleeper_id] if multi else ""

    cards, skipped = make_cards(pick, week)
    if skipped:
        print("Skipped: " + ", ".join(skipped), file=sys.stderr)
    if cards.empty:
        sys.exit("No players to decide on.")

    if args.save_cards:
        cards.to_parquet(args.save_cards)
    if args.dry_run:
        for s in cards.state:
            print(s, "\n")
        return

    try:
        p_all, p_gbm, p_llm, tiers = score_cards(cards, args.ranker, args.model)
    except RuntimeError as e:
        sys.exit(str(e))
    out = []
    for i, x in enumerate(cards.itertuples()):
        row = {"player": x.full_name, "pos": x.position, "team": x.team,
               "opp": ("vs " if x.is_home else "@ ") + x.opp, "injury": x.report_status if isinstance(x.report_status, str) else "",
               "P(START)": round(float(p_all[i]), 3)}
        if args.ranker == "blend":
            row.update({"P gbm": round(float(p_gbm[i]), 3), "P llm": round(float(p_llm[i]), 3)})
        if p_llm is not None:
            row["tier"] = None if tiers[i] is None else round(tiers[i], 2)
        row.update({"kicked_off": bool(x.kicked_off), "sleeper_id": x.sleeper_id, "league": getattr(x, "league", "")})
        out.append(row)
    res = pd.DataFrame(out)
    pd.set_option("display.width", 160)
    who = {"gbm": "gradient boosting", "llm": f"Unsloth model {args.model}", "blend": "average of gradient boosting and the Unsloth model"}[args.ranker]
    print(f"\n{season} Week {week} start/sit, ranked by P(START) from {who}"
          + ("\n(tier: 0 = outside starter range, 1 = low-end starter, 2 = top tier)" if p_llm is not None else ""))

    if args.all:
        # no lineup to fill: rank everyone at each position and call the usual starter count START
        res["pos"] = pd.Categorical(res.pos, SKILL, ordered=True)
        res = res.sort_values(["pos", "P(START)"], ascending=[True, False])
        res.insert(0, "rank", res.groupby("pos", observed=True).cumcount() + 1)
        res["call"] = np.where(res["rank"] <= res.pos.astype(str).map(STARTERS), "START", "SIT")
        res = res.drop(columns=["sleeper_id", "league"])
        if not res.kicked_off.any():
            res = res.drop(columns="kicked_off")
        print(res.to_string(index=False))
    else:
        # fill each league's lineup slots from the highest P(START) down
        parts = []
        for name, (slots, pids) in league_info.items():
            lg = res[res.sleeper_id.isin(pids)].drop(columns="league").copy()
            lg = fill_lineup(lg, slots)
            lg.insert(0, "league", name)
            parts.append(lg)
            print(f"\n== {name} ==")
            show = lg.drop(columns=["league", "sleeper_id"] + ([] if lg.kicked_off.any() else ["kicked_off"]))
            print(show.to_string(index=False))
            open_slots = [s for s in lineup_slots(slots) if s not in set(lg.slot)]
            if open_slots:
                print(f"  Not enough healthy players to fill: {', '.join(open_slots)}")
        res = pd.concat(parts).drop(columns="sleeper_id")
        if len(league_info) == 1:
            res = res.drop(columns="league")
    path = args.out or f"startsit_{season}_wk{week}.csv"
    res.to_csv(path, index=False)
    print(f"\nSaved to {path}")


if __name__ == "__main__":
    main()
