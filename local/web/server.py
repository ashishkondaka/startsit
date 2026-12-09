"""Local website for the start/sit model.

    bash startsit.sh web        then open http://localhost:8787

Sign in with a Sleeper username (Sleeper's public API is read-only and needs no password), see your
lineup, and press Analyze to get the model's pick for every lineup slot, from your own roster and from
the players nobody in the league has rostered.

Standard library only: this serves web/static and a small JSON API, on this computer only (127.0.0.1).
It reuses live.py for everything the model sees, so the website and the command line always agree.
"""
import json, math, os, re, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATIC = HERE / "static"
CACHE = HERE / ".cache"
os.chdir(ROOT)                      # gbm_model.pkl and config.env are read relative to the project folder
sys.path.insert(0, str(ROOT))


def read_config():
    cfg = {"MODEL": "default", "RANKER": "blend", "UNSLOTH_URL": "http://localhost:8888/v1/systemone"}
    path = ROOT / "config.env"
    if path.exists():
        for line in path.read_text().splitlines():
            m = re.match(r'\s*([A-Z_]+)="?(.*?)"?\s*$', line)
            if m and not line.lstrip().startswith("#"):
                cfg[m.group(1)] = m.group(2)
    return cfg


CFG = read_config()
PUBLIC = os.environ.get("PUBLIC") == "1"   # hosted for other people: no local model, open to any address, rate limited
if PUBLIC:
    CFG["RANKER"] = "gbm"
os.environ.setdefault("UNSLOTH_URL", CFG["UNSLOTH_URL"])   # decision_api.py reads this when imported

import pandas as pd   # noqa: E402
import live           # noqa: E402
import gbm            # noqa: E402

SLEEPER = live.SLEEPER
SLOT_ELIGIBLE = live.SLOT_ELIGIBLE
SLOT_ORDER = list(SLOT_ELIGIBLE)
FA_PER_POS = 5        # free agents kept per position after the gradient-boosting pass
FA_SHOWN = 3          # of those, how many are listed under "Best available"
MIN_GAIN = 0.02       # a free agent must beat a starter by this much P(START) to be suggested
CAND_TTL = 10 * 60    # seconds the NFL data table is reused before it is rebuilt
PLAYERS_TTL = 24 * 3600  # Sleeper asks that the full player list be fetched at most once a day
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,40}$")
ID_RE = re.compile(r"^\d{1,24}$")


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def sleeper(path):
    try:
        return live.get_json(f"{SLEEPER}{path}")
    except Exception as e:  # noqa: BLE001
        raise ApiError(f"Couldn't reach Sleeper ({type(e).__name__}). Check your internet connection and try again.", 502) from None


# ---------- Sleeper player names (for showing a lineup before the model runs) ----------

_players_lock = threading.Lock()
_players = {"at": 0.0, "map": None}


def players_map():
    """Sleeper id -> {name, pos, team, injury}. Cached in memory and on disk for a day."""
    with _players_lock:
        if _players["map"] is not None and time.time() - _players["at"] < PLAYERS_TTL:
            return _players["map"]
        path = CACHE / "sleeper_players.json"
        if path.exists() and time.time() - path.stat().st_mtime < PLAYERS_TTL:
            try:
                _players.update(at=path.stat().st_mtime, map=json.loads(path.read_text()))
                return _players["map"]
            except ValueError:
                pass
        raw = sleeper("/players/nfl")
        slim = {}
        for pid, p in raw.items():
            name = p.get("full_name") or " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x)
            slim[str(pid)] = {"name": name or str(pid), "pos": p.get("position") or "", "team": p.get("team") or "",
                              "injury": p.get("injury_status") or ""}
        CACHE.mkdir(exist_ok=True)
        path.write_text(json.dumps(slim))
        _players.update(at=time.time(), map=slim)
        return slim


def basic_player(pid, pm):
    """What we know about a player from Sleeper alone."""
    pid = str(pid)
    p = pm.get(pid)
    if not p:
        return {"id": pid, "name": pid, "pos": "", "team": "", "injury": ""}
    return {"id": pid, "name": p["name"], "pos": p["pos"], "team": p["team"], "injury": p["injury"]}


# ---------- account and lineup ----------

def get_user(username):
    if not USERNAME_RE.match(username or ""):
        raise ApiError("That doesn't look like a Sleeper username. Use the one shown on your Sleeper profile.")
    user = sleeper(f"/user/{username}")
    if not user or not user.get("user_id"):
        raise ApiError(f"No Sleeper account named “{username}”. Check the username on your Sleeper profile.", 404)
    state = sleeper("/state/nfl") or {}
    season = str(state.get("league_season") or state.get("season") or time.gmtime().tm_year)
    leagues = sleeper(f"/user/{user['user_id']}/leagues/nfl/{season}") or []
    return {
        "user": {"user_id": user["user_id"], "username": user.get("username") or username,
                 "display_name": user.get("display_name") or username, "avatar": user.get("avatar")},
        "season": season,
        "week": state.get("week"),
        "leagues": [{"league_id": str(l["league_id"]), "name": (l.get("name") or "League").strip(),
                     "avatar": l.get("avatar"), "teams": l.get("total_rosters"),
                     "scoring": scoring_label(l)} for l in leagues],
    }


def scoring_label(league):
    rec = (league.get("scoring_settings") or {}).get("rec")
    return {1: "PPR", 0.5: "Half PPR", 0: "Standard"}.get(rec, "Custom scoring" if rec is not None else "")


def league_bundle(user_id, league_id):
    """League, its rosters, and the caller's roster in it."""
    if not ID_RE.match(user_id or "") or not ID_RE.match(league_id or ""):
        raise ApiError("Missing or malformed account or league id.")
    league = sleeper(f"/league/{league_id}")
    if not league:
        raise ApiError("That league no longer exists on Sleeper.", 404)
    rosters = sleeper(f"/league/{league_id}/rosters") or []
    mine = next((r for r in rosters if r.get("owner_id") == user_id or user_id in (r.get("co_owners") or [])), None)
    if mine is None:
        raise ApiError("You don't have a team in this league.", 404)
    return league, rosters, mine


def lineup_shape(league, mine):
    """Starting slots (Sleeper lists starters in the order of the non-bench roster positions) and who is in them."""
    slots = [s for s in (league.get("roster_positions") or live.DEFAULT_SLOTS) if s != "BN"]
    starters = [str(x) if x not in (None, 0, "0", "") else None for x in (mine.get("starters") or [])]
    starters = (starters + [None] * len(slots))[:len(slots)]
    return slots, starters


def get_lineup(user_id, league_id):
    league, _, mine = league_bundle(user_id, league_id)
    pm = players_map()
    slots, starters = lineup_shape(league, mine)
    reserve = {str(p) for p in (mine.get("reserve") or [])} | {str(p) for p in (mine.get("taxi") or [])}
    started = {s for s in starters if s}
    bench = []
    for pid in (str(p) for p in (mine.get("players") or [])):
        if pid not in started:
            b = basic_player(pid, pm)
            b["where"] = "IR" if pid in reserve else ""
            bench.append(b)
    pos_order = {p: i for i, p in enumerate(["QB", "RB", "WR", "TE", "K", "DEF"])}
    bench.sort(key=lambda b: (b["where"] == "IR", pos_order.get(b["pos"], 9), b["name"]))
    team_name = ""
    try:
        users = sleeper(f"/league/{league_id}/users") or []
        me = next((u for u in users if u.get("user_id") == user_id), None)
        team_name = ((me or {}).get("metadata") or {}).get("team_name") or ""
    except ApiError:
        pass
    return {
        "league": {"league_id": str(league_id), "name": (league.get("name") or "League").strip(),
                   "scoring": scoring_label(league), "teams": league.get("total_rosters")},
        "team_name": team_name,
        "starters": [{"slot": s, "modeled": s in SLOT_ELIGIBLE, "player": basic_player(pid, pm) if pid else None}
                     for s, pid in zip(slots, starters)],
        "bench": bench,
    }


# ---------- the model ----------

_cand_lock = threading.Lock()
_cand = {}  # week or None -> (built_at, cand, season, week)


def candidates(week):
    """live.py's table of every active skill player for the week, rebuilt at most every CAND_TTL seconds."""
    with _cand_lock:
        hit = _cand.get(week)
        if hit and time.time() - hit[0] < CAND_TTL:
            return hit[1], hit[2], hit[3]
        cand, season, wk = live.build_candidates(week=week)
        cand = cand.dropna(subset=["sleeper_id"]).drop_duplicates("sleeper_id").reset_index(drop=True)
        entry = (time.time(), cand, season, wk)
        _cand[week] = entry
        _cand[wk] = entry
        return cand, season, wk


def num(x, digits=3):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else round(x, digits)


def scored_player(x, fa):
    injury = x.report_status if isinstance(x.report_status, str) else ""
    return {"id": str(x.sleeper_id), "name": x.full_name, "pos": x.position, "team": x.team,
            "opp": ("vs " if x.is_home else "@ ") + str(x.opp), "injury": injury,
            "l4": num(x.l4_ppg, 1), "p": num(x.p), "p_gbm": num(x.p_gbm), "p_llm": num(x.p_llm), "tier": num(x.tier, 2),
            "locked": bool(x.kicked_off == True), "fa": fa}  # noqa: E712


def fill(slots, fixed, pool):
    """Give each open model slot the best eligible player left in pool (sorted by p, best first),
    most restrictive slots first so flex spots go to whoever is left. Same rule as live.fill_lineup."""
    out = dict(fixed)
    used = {p["id"] for p in fixed.values() if p}
    todo = sorted((i for i, s in enumerate(slots) if s in SLOT_ELIGIBLE and i not in fixed),
                  key=lambda i: (SLOT_ORDER.index(slots[i]), i))
    for i in todo:
        for p in pool:
            if p["id"] not in used and p["pos"] in SLOT_ELIGIBLE[slots[i]]:
                out[i] = p
                used.add(p["id"])
                break
    return out


def why_unscored(row, week):
    """Why a rostered skill player got no P(START): the same checks live.make_cards applies."""
    if row is None:
        return "Not active"
    if pd.isna(row.opp):
        return "Bye week"
    if row.report_status in live.OUT_STATUSES:
        return {"Out": "Ruled out", "IR": "On injured reserve", "PUP": "On the PUP list", "Sus": "Suspended"}.get(row.report_status, str(row.report_status))
    if pd.isna(row.l4_ppg) and week > 1 and pd.isna(row.prev_szn_ppg):
        return "No NFL games yet"
    return ""


def analyze(user_id, league_id, week, job):
    job.stage("Reading your league on Sleeper")
    league, rosters, mine = league_bundle(user_id, league_id)
    pm = players_map()
    slots, starters = lineup_shape(league, mine)
    my_ids = [str(p) for p in (mine.get("players") or [])]
    reserve = {str(p) for p in (mine.get("reserve") or [])} | {str(p) for p in (mine.get("taxi") or [])}
    taken = {str(p) for r in rosters for p in (r.get("players") or [])}

    job.stage("Loading this week's NFL data")
    cand, season, wk = candidates(week)
    by_id = cand.set_index("sleeper_id", drop=False)
    kicked = cand.kicked_off.eq(True)

    mine_df = cand[cand.sleeper_id.isin(my_ids)]
    fa_df = cand[~cand.sleeper_id.isin(taken) & ~kicked
                 & (cand.l4_ppg.notna() | ((wk == 1) & cand.prev_szn_ppg.notna()))
                 & (cand.weeks_since_game.isna() | (cand.weeks_since_game <= 4))]
    cards, _ = live.make_cards(pd.concat([mine_df, fa_df]), wk)
    if cards.empty:
        raise ApiError("None of your players can be scored this week (byes, injuries, or the season is over).")

    job.stage(f"Scoring {len(cards)} players: your roster and every available free agent")
    cards["is_fa"] = ~cards.sleeper_id.isin(my_ids)
    cards["p_gbm"] = gbm.score(cards)
    # free agents worth a closer look: the best few at each position
    fa_rank = cards[cards.is_fa].groupby("position").p_gbm.rank(ascending=False, method="first")
    keep = cards[~cards.is_fa | cards.index.isin(fa_rank[fa_rank <= FA_PER_POS].index)].copy()
    keep["p_llm"], keep["tier"] = float("nan"), float("nan")

    ranker, note = CFG.get("RANKER", "blend"), ""
    if ranker in ("llm", "blend"):
        try:
            from decision_api import decide
            for i, x in enumerate(keep.itertuples(), 1):
                job.stage(f"Asking your fine-tuned model about {x.full_name}", i - 1, len(keep))
                p, tier, _ = decide(x.state, model=CFG.get("MODEL", "default"), url=CFG["UNSLOTH_URL"])
                keep.loc[x.Index, ["p_llm", "tier"]] = [p, tier if tier is not None else float("nan")]
        except Exception as e:  # noqa: BLE001
            print(f"Decision API unavailable, using gradient boosting only: {e}", file=sys.stderr)
            keep["p_llm"], keep["tier"] = float("nan"), float("nan")
            ranker = "gbm"
            note = ("Your fine-tuned model isn't reachable, so these picks use gradient boosting alone. To blend "
                    "both, open Unsloth Studio, turn on Settings > API > Decision API > Serve requests, and analyze again.")
    keep["p"] = {"gbm": keep.p_gbm, "llm": keep.p_llm, "blend": (keep.p_gbm + keep.p_llm) / 2}[ranker]

    job.stage("Setting your lineup")
    scored = {str(x.sleeper_id): scored_player(x, bool(x.is_fa)) for x in keep.itertuples()}
    mine_scored = sorted((p for p in scored.values() if not p["fa"]), key=lambda p: -p["p"])
    fa_scored = sorted((p for p in scored.values() if p["fa"]), key=lambda p: -p["p"])

    def describe(pid):
        """A rostered player as shown in the result, scored or not."""
        if pid in scored:
            return dict(scored[pid])
        b = basic_player(pid, pm)
        row = by_id.loc[pid] if pid in by_id.index else None
        if b["pos"] in live.SKILL:
            b["note"] = why_unscored(row, wk)
        b["locked"] = bool(row is not None and row.kicked_off == True)  # noqa: E712
        if row is not None and isinstance(row.report_status, str):
            b["injury"] = row.report_status
        return b

    # a starter whose game has kicked off can't be moved; a bench player whose game has kicked off can't be started
    fixed = {}
    for i, pid in enumerate(starters):
        if pid and slots[i] in SLOT_ELIGIBLE and describe(pid).get("locked"):
            fixed[i] = describe(pid)
    locked_ids = {p["id"] for p in fixed.values()}
    pool = [p for p in mine_scored if not p["locked"] and p["id"] not in locked_ids]
    best = fill(slots, fixed, pool)

    # free agents: each one is offered in place of the weakest starter he could replace, if he is clearly better
    upgrades, has_upgrade = {}, set()
    for fa in fa_scored:
        open_slots = [i for i, s in enumerate(slots) if s in SLOT_ELIGIBLE and i not in fixed and i not in has_upgrade
                      and fa["pos"] in SLOT_ELIGIBLE[s]]
        if not open_slots:
            continue
        i = min(open_slots, key=lambda i: best[i]["p"] if best.get(i) else -1)
        floor = best[i]["p"] if best.get(i) else 0.0
        if best.get(i) is None or fa["p"] - floor >= MIN_GAIN:
            upgrades[i] = {"player": fa, "gain": round(fa["p"] - floor, 3)}
            has_upgrade.add(i)

    started_now = {s for s in starters if s}
    lineup, picked = [], set()
    for i, s in enumerate(slots):
        current = describe(starters[i]) if starters[i] else None
        if s not in SLOT_ELIGIBLE:
            lineup.append({"slot": s, "modeled": False, "pick": current, "status": "unmodeled"})
            continue
        pick = best.get(i)
        if pick:
            picked.add(pick["id"])
        status = ("empty" if pick is None else "locked" if i in fixed
                  else "keep" if pick["id"] in started_now else "start")
        lineup.append({"slot": s, "modeled": True, "pick": pick, "status": status, "upgrade": upgrades.get(i)})

    bench = []
    for pid in my_ids:
        if pid in picked or any(l["pick"] and l["pick"]["id"] == pid for l in lineup):
            continue
        b = describe(pid)
        b["was_starting"] = pid in started_now
        b["where"] = "IR" if pid in reserve else ""
        if b.get("p") is not None and b.get("locked") and not b["was_starting"]:
            b["note"] = "Game started"
        bench.append(b)
    bench.sort(key=lambda b: (b.get("p") is None, -(b.get("p") or 0), b["name"]))

    available = {}
    for fa in fa_scored:
        available.setdefault(fa["pos"], [])
        if len(available[fa["pos"]]) < FA_SHOWN:
            available[fa["pos"]].append(fa)

    modeled = [l for l in lineup if l["modeled"]]
    return {
        "season": season, "week": wk, "ranker": ranker, "note": note,
        "model": CFG.get("MODEL", "") if ranker != "gbm" else "",
        "scoring": scoring_label(league),
        "lineup": lineup, "bench": bench,
        "available": [{"pos": pos, "players": available[pos]} for pos in live.SKILL if available.get(pos)],
        "summary": {
            "changes": sum(1 for l in modeled if l["status"] == "start"),
            "sit": [b["name"] for b in bench if b["was_starting"]],
            "locked": sum(1 for l in modeled if l["status"] == "locked"),
            "open": len(modeled) - len(fixed),
            "empty": sum(1 for l in modeled if l["status"] == "empty"),
            "upgrades": len(upgrades),
            "free_agents_scored": int(cards.is_fa.sum()),
        },
        "generated_at": int(time.time()),
    }


# ---------- jobs: the analysis takes a while, so the page starts it and polls ----------

class Job:
    def __init__(self):
        self.id = uuid.uuid4().hex
        self.state = {"status": "running", "stage": "Starting", "done": 0, "total": 0}
        self.created = time.time()

    def stage(self, text, done=0, total=0):
        self.state = {"status": "running", "stage": text, "done": done, "total": total}


# ---------- limits for the hosted site: a few people sharing one small server ----------

_hits = {}
_hits_lock = threading.Lock()
LIMITS = {"analyze": (10, 600), "api": (120, 60)}   # (requests, per seconds) for each visitor
MAX_WAITING = 20                                     # analyses allowed to queue up


def allow(ip, kind):
    limit, window = LIMITS[kind]
    now = time.time()
    with _hits_lock:
        if len(_hits) > 5000:
            _hits.clear()
        recent = [t for t in _hits.get((ip, kind), []) if now - t < window]
        ok = len(recent) < limit
        if ok:
            recent.append(now)
        _hits[(ip, kind)] = recent
    return ok


_jobs = {}
_jobs_lock = threading.Lock()
_model_lock = threading.Lock()  # one analysis at a time: the Decision API serves one model


def start_job(user_id, league_id, week):
    job = Job()
    with _jobs_lock:
        if sum(1 for j in _jobs.values() if j.state["status"] == "running") >= MAX_WAITING:
            raise ApiError("The site is busy right now. Try again in a minute.", 503)
        for k in [k for k, j in _jobs.items() if time.time() - j.created > 3600]:
            del _jobs[k]
        _jobs[job.id] = job

    def run():
        if _model_lock.locked():
            job.stage("Waiting for another analysis to finish")
        with _model_lock:
            try:
                job.state = {"status": "done", "result": analyze(user_id, league_id, week, job)}
            except ApiError as e:
                job.state = {"status": "error", "error": str(e)}
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                job.state = {"status": "error", "error": f"The model run failed: {type(e).__name__}: {e}"}

    threading.Thread(target=run, daemon=True).start()
    return job.id


# ---------- HTTP ----------

TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}


class Handler(BaseHTTPRequestHandler):
    server_version = "startsit"
    timeout = 30                # drop connections that stall

    def log_message(self, fmt, *args):
        if "/api/job" not in str(args[0] if args else ""):
            super().log_message(fmt, *args)

    def send_json(self, obj, status=200):
        body = json.dumps(obj, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_static(self, name):
        path = (STATIC / name).resolve()
        if STATIC not in path.parents or not path.is_file() or path.suffix not in TYPES:
            self.send_error(404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", TYPES[path.suffix])
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' https://sleepercdn.com data:; object-src 'none'; base-uri 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def client_ip(self):
        fwd = self.headers.get("X-Forwarded-For")          # set by the host's proxy
        return (fwd.split(",")[0].strip() if PUBLIC and fwd else self.client_address[0])[:64]

    def local_only(self):
        """Refuse requests another website tricked the browser into sending here."""
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin")
        if PUBLIC:
            kind = "analyze" if self.command == "POST" else "api"
            if (self.command == "POST" or self.path.startswith("/api/")) and not allow(self.client_ip(), kind):
                self.send_json({"error": "Too many requests. Give it a few minutes and try again."}, 429)
                return False
            if self.command == "POST" and origin is not None and urlparse(origin).netloc != (self.headers.get("Host") or ""):
                self.send_json({"error": "Requests must come from this site."}, 403)
                return False
            return True
        ok_host = host in ("localhost", "127.0.0.1")
        ok_origin = origin is None or urlparse(origin).hostname in ("localhost", "127.0.0.1")
        if not (ok_host and ok_origin):
            self.send_json({"error": "This site only answers on localhost."}, 403)
            return False
        return True

    def do_GET(self):
        if not self.local_only():
            return
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/":
                self.send_static("index.html")
            elif url.path == "/api/user":
                self.send_json(get_user(q.get("username", "").strip()))
            elif url.path == "/api/lineup":
                self.send_json(get_lineup(q.get("user_id", ""), q.get("league_id", "")))
            elif url.path == "/api/job":
                job = _jobs.get(q.get("id", ""))
                if job is None:
                    raise ApiError("That analysis is no longer available. Press Analyze again.", 404)
                self.send_json(job.state)
            elif url.path.startswith("/api/"):
                raise ApiError("Unknown address.", 404)
            else:
                self.send_static(url.path.lstrip("/"))
        except ApiError as e:
            self.send_json({"error": str(e)}, e.status)
        except BrokenPipeError:
            pass

    def do_POST(self):
        if not self.local_only():
            return
        try:
            if urlparse(self.path).path != "/api/analyze":
                raise ApiError("Unknown address.", 404)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 4096:
                raise ApiError("Request too large.", 413)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                raise ApiError("Malformed request.") from None
            user_id, league_id = str(body.get("user_id", "")), str(body.get("league_id", ""))
            if not ID_RE.match(user_id) or not ID_RE.match(league_id):
                raise ApiError("Missing or malformed account or league id.")
            week = body.get("week")
            if week is not None and not (isinstance(week, int) and 1 <= week <= 18):
                raise ApiError("Week must be between 1 and 18.")
            self.send_json({"job": start_job(user_id, league_id, week)})
        except ApiError as e:
            self.send_json({"error": str(e)}, e.status)


def main():
    port = int(os.environ.get("PORT", "7860" if PUBLIC else "8787"))
    if not os.path.exists(gbm.MODEL_FILE):
        sys.exit(f"No {gbm.MODEL_FILE} yet. Run:  bash startsit.sh rebuild")
    try:
        httpd = ThreadingHTTPServer(("0.0.0.0" if PUBLIC else "127.0.0.1", port), Handler)
    except OSError as e:
        sys.exit(f"Can't use port {port} ({e.strerror}). It may already be running; otherwise try:  PORT=8788 bash startsit.sh web")
    print(f"Start/sit is running at http://localhost:{port}   (Ctrl+C to stop)", file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)


if __name__ == "__main__":
    main()
