"""Hosted start/sit site (Vercel function). Standard library only.

It has no model of its own. publish.py, run on the owner's computer, scores every player ahead of time and
deploys scores.json with the site; this function reads a Sleeper league and fills the lineup from those scores, with the
same rules as the local site (web/server.py).
"""
import json, re, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SLEEPER = "https://api.sleeper.app/v1"
SKILL = ["QB", "RB", "WR", "TE"]
SLOT_ELIGIBLE = {"QB": {"QB"}, "RB": {"RB"}, "WR": {"WR"}, "TE": {"TE"},
                 "WRRB_FLEX": {"RB", "WR"}, "REC_FLEX": {"WR", "TE"}, "FLEX": {"RB", "WR", "TE"},
                 "SUPER_FLEX": {"QB", "RB", "WR", "TE"}}
SLOT_ORDER = list(SLOT_ELIGIBLE)
DEFAULT_SLOTS = ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX"]
FA_PER_POS = 5        # free agents considered per position
FA_SHOWN = 3          # of those, how many are listed under "Best available"
MIN_GAIN = 0.02       # a free agent must beat a starter by this much P(START) to be suggested
STALE_AFTER = 36 * 3600
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,40}$")
ID_RE = re.compile(r"^\d{1,24}$")
BUNDLED = [Path(__file__).resolve().parent.parent / "data" / "scores.json", Path.cwd() / "data" / "scores.json"]


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


try:  # python.org Python on macOS ships without root certificates; Vercel's Linux has them
    import ssl, certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = None


def get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "startsit"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.load(r)


def sleeper(path):
    try:
        return get_json(f"{SLEEPER}{path}")
    except Exception as e:  # noqa: BLE001
        raise ApiError(f"Couldn't reach Sleeper ({type(e).__name__}). Try again in a moment.", 502) from None


# ---------- the scores publish.py made ----------

_scores = None


def scores():
    """scores.json ships inside each deployment, so it is read once per running copy of this function."""
    global _scores
    if _scores is None:
        for path in BUNDLED:
            try:
                _scores = json.loads(path.read_text())
                break
            except (OSError, ValueError):
                pass
        if _scores is None:
            raise ApiError("Scores aren't available yet. Try again shortly.", 503)
    return _scores


def basic_player(pid, names):
    """What we know about a player from Sleeper alone."""
    pid = str(pid)
    n = names.get(pid)
    if not n:
        return {"id": pid, "name": pid, "pos": "", "team": "", "injury": ""}
    return {"id": pid, "name": n[0], "pos": n[1], "team": n[2], "injury": n[3]}


# ---------- account and lineup ----------

def scoring_label(league):
    rec = (league.get("scoring_settings") or {}).get("rec")
    return {1: "PPR", 0.5: "Half PPR", 0: "Standard"}.get(rec, "Custom scoring" if rec is not None else "")


def get_user(username):
    if not USERNAME_RE.match(username or ""):
        raise ApiError("That doesn't look like a Sleeper username. Use the one shown on your Sleeper profile.")
    user = sleeper(f"/user/{username}")
    if not user or not user.get("user_id"):
        raise ApiError(f"No Sleeper account named “{username}”. Check the username on your Sleeper profile.", 404)
    data = scores()
    season = str(data.get("season") or time.gmtime().tm_year)
    leagues = sleeper(f"/user/{user['user_id']}/leagues/nfl/{season}") or []
    return {
        "user": {"user_id": user["user_id"], "username": user.get("username") or username,
                 "display_name": user.get("display_name") or username, "avatar": user.get("avatar")},
        "season": season,
        "week": data.get("current_week"),
        "weeks": sorted(int(w) for w in data["weeks"]),
        "leagues": [{"league_id": str(l["league_id"]), "name": (l.get("name") or "League").strip(),
                     "avatar": l.get("avatar"), "teams": l.get("total_rosters"),
                     "scoring": scoring_label(l)} for l in leagues],
    }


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
    slots = [s for s in (league.get("roster_positions") or DEFAULT_SLOTS) if s != "BN"]
    starters = [str(x) if x not in (None, 0, "0", "") else None for x in (mine.get("starters") or [])]
    starters = (starters + [None] * len(slots))[:len(slots)]
    return slots, starters


def get_lineup(user_id, league_id):
    league, _, mine = league_bundle(user_id, league_id)
    names = scores()["names"]
    slots, starters = lineup_shape(league, mine)
    reserve = {str(p) for p in (mine.get("reserve") or [])} | {str(p) for p in (mine.get("taxi") or [])}
    started = {s for s in starters if s}
    bench = []
    for pid in (str(p) for p in (mine.get("players") or [])):
        if pid not in started:
            b = basic_player(pid, names)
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
        "starters": [{"slot": s, "modeled": s in SLOT_ELIGIBLE, "player": basic_player(pid, names) if pid else None}
                     for s, pid in zip(slots, starters)],
        "bench": bench,
    }


# ---------- setting the lineup ----------

def fill(slots, fixed, pool):
    """Give each open model slot the best eligible player left in pool (sorted by p, best first),
    most restrictive slots first so flex spots go to whoever is left."""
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


def analyze(user_id, league_id, week):
    league, rosters, mine = league_bundle(user_id, league_id)
    data = scores()
    names = data["names"]
    wk = week if week is not None else data.get("current_week")
    snap = data["weeks"].get(str(wk))
    if snap is None:
        raise ApiError(f"Week {wk} hasn't been scored yet. Check back later.", 404)
    players, unscored, kick = snap["players"], snap["unscored"], snap["kick"]
    now = time.time()

    slots, starters = lineup_shape(league, mine)
    my_ids = [str(p) for p in (mine.get("players") or [])]
    mine_set = set(my_ids)
    reserve = {str(p) for p in (mine.get("reserve") or [])} | {str(p) for p in (mine.get("taxi") or [])}
    taken = {str(p) for r in rosters for p in (r.get("players") or [])}

    def kicked(team):
        return bool(team) and team in kick and kick[team] <= now

    def scored_player(pid, fa):
        p = {k: v for k, v in players[pid].items() if k != "fa_ok"}
        p["locked"] = kicked(p["team"])
        p["fa"] = fa
        return p

    scored = {pid: scored_player(pid, False) for pid in my_ids if pid in players}
    mine_scored = sorted(scored.values(), key=lambda p: -p["p"])
    if not mine_scored:
        raise ApiError("None of your players can be scored this week (byes, injuries, or the season is over).")

    # free agents: on nobody's roster, playing lately, game not started; the best few at each position
    fa_all = [scored_player(pid, True) for pid, p in players.items()
              if pid not in taken and pid not in mine_set and p["fa_ok"] and not kicked(p["team"])]
    fa_all.sort(key=lambda p: -p["p"])
    per_pos, fa_scored = {}, []
    for p in fa_all:
        per_pos[p["pos"]] = per_pos.get(p["pos"], 0) + 1
        if per_pos[p["pos"]] <= FA_PER_POS:
            fa_scored.append(p)

    def describe(pid):
        """A rostered player as shown in the result, scored or not."""
        if pid in scored:
            return dict(scored[pid])
        b = basic_player(pid, names)
        u = unscored.get(pid)
        if b["pos"] in SKILL:
            b["note"] = u["note"] if u else "Not active"
        b["locked"] = kicked(u["team"]) if u else False
        if u and u["injury"]:
            b["injury"] = u["injury"]
        return b

    # a starter whose game has kicked off can't be moved; a bench player whose game has kicked off can't be started
    fixed = {}
    for i, pid in enumerate(starters):
        if pid and slots[i] in SLOT_ELIGIBLE and describe(pid).get("locked"):
            fixed[i] = describe(pid)
    locked_ids = {p["id"] for p in fixed.values()}
    pool = [p for p in mine_scored if not p["locked"] and p["id"] not in locked_ids]
    best = fill(slots, fixed, pool)

    # each free agent is offered in place of the weakest starter he could replace, if he is clearly better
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

    scores_at = int(data.get("generated_at") or 0)
    note = ""
    if now - scores_at > STALE_AFTER:
        days = int((now - scores_at) // 86400)
        note = (f"These scores were last refreshed {days} days ago" if days >= 2 else "These scores are more than a day old")
        note += ", so newer injury news isn't reflected."
    modeled = [l for l in lineup if l["modeled"]]
    return {
        "season": data.get("season"), "week": wk, "ranker": snap["ranker"], "note": note, "model": "",
        "scoring": scoring_label(league),
        "lineup": lineup, "bench": bench,
        "available": [{"pos": pos, "players": available[pos]} for pos in SKILL if available.get(pos)],
        "summary": {
            "changes": sum(1 for l in modeled if l["status"] == "start"),
            "sit": [b["name"] for b in bench if b["was_starting"]],
            "locked": sum(1 for l in modeled if l["status"] == "locked"),
            "open": len(modeled) - len(fixed),
            "empty": sum(1 for l in modeled if l["status"] == "empty"),
            "upgrades": len(upgrades),
            "free_agents_scored": len(fa_all),
        },
        "generated_at": int(now), "scores_at": scores_at,
    }


# ---------- limits: a courtesy cap per visitor (each warm copy of this function counts separately) ----------

_hits = {}
_hits_lock = threading.Lock()
LIMIT, WINDOW = 90, 60


def allow(ip):
    now = time.time()
    with _hits_lock:
        if len(_hits) > 5000:
            _hits.clear()
        recent = [t for t in _hits.get(ip, []) if now - t < WINDOW]
        ok = len(recent) < LIMIT
        if ok:
            recent.append(now)
        _hits[ip] = recent
    return ok


# ---------- HTTP ----------

class handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, obj, status=200):
        body = json.dumps(obj, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def guard(self):
        ip = (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()[:64]
        if not allow(ip):
            self.send_json({"error": "Too many requests. Give it a minute and try again."}, 429)
            return False
        return True

    def do_GET(self):
        if not self.guard():
            return
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/api/user":
                self.send_json(get_user(q.get("username", "").strip()))
            elif url.path == "/api/lineup":
                self.send_json(get_lineup(q.get("user_id", ""), q.get("league_id", "")))
            else:
                raise ApiError("Unknown address.", 404)
        except ApiError as e:
            self.send_json({"error": str(e)}, e.status)
        except Exception as e:  # noqa: BLE001
            self.send_json({"error": f"Something went wrong ({type(e).__name__})."}, 500)

    def do_POST(self):
        if not self.guard():
            return
        try:
            if urlparse(self.path).path != "/api/analyze":
                raise ApiError("Unknown address.", 404)
            origin = self.headers.get("Origin")
            if origin is not None and urlparse(origin).netloc != (self.headers.get("Host") or ""):
                raise ApiError("Requests must come from this site.", 403)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 4096:
                raise ApiError("Request too large.", 413)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                raise ApiError("Malformed request.") from None
            if not isinstance(body, dict):
                raise ApiError("Malformed request.")
            user_id, league_id = str(body.get("user_id", "")), str(body.get("league_id", ""))
            if not ID_RE.match(user_id) or not ID_RE.match(league_id):
                raise ApiError("Missing or malformed account or league id.")
            week = body.get("week")
            if week is not None and not (isinstance(week, int) and 1 <= week <= 18):
                raise ApiError("Week must be between 1 and 18.")
            self.send_json({"result": analyze(user_id, league_id, week)})
        except ApiError as e:
            self.send_json({"error": str(e)}, e.status)
        except Exception as e:  # noqa: BLE001
            self.send_json({"error": f"Something went wrong ({type(e).__name__})."}, 500)
