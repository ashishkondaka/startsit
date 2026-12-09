"""Keep the models current, unattended. Runs nightly on the Mac (bash retrain.sh install); most nights it does nothing.

When a new NFL week has finished:
  1. pull fresh nflverse data and rebuild the labeled player cards. The latest 4 finished weeks are held out
     for testing; everything before them is training data.
  2. retrain gradient boosting (seconds).

Every 4 weeks (or `bash retrain.sh now`), on a Tuesday or Wednesday night with the Mac on power:
  3. start a fine-tuning run in Unsloth Studio on the new training data and wait for it to finish
  4. score the new model and the current one on the 4 held-out weeks. Neither has seen them: every model is
     trained only on data older than the held-out weeks of its day.
  5. switch config.env to the new model only if it is at least as good (AUC not lower, ranked accuracy within a
     point). Otherwise keep the current one. The laptop worker notices a switch and rescores upcoming games.

Anything unexpected stops the run and leaves the current model in place. Details go to retrain.log.
"""
import argparse, csv, json, math, os, re, subprocess, sys, time, urllib.error, urllib.request, uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
PY = str(ROOT / ".venv" / "bin" / "python")
STATE, LOCK, CONFIG = ROOT / "retrain_state.json", ROOT / ".training", ROOT / "config.env"
TRAIN_CONFIG = ROOT / "train_v2_decision.json"
UNSLOTH = os.environ.get("UNSLOTH_BASE", "http://127.0.0.1:8888")
SEASON = 2026
HOLDOUT_WEEKS = 4          # the latest finished weeks, kept out of training and used to test
RETRAIN_EVERY = 4          # fine-tune again once this many new weeks of training data exist
MAX_TRAIN_HOURS = 16
CUT = {"QB": 12, "RB": 24, "WR": 24, "TE": 12}


def log(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(ROOT / "retrain.log", "a") as fh:
        fh.write(line + "\n")


def run(*cmd, env=None):
    log("$ " + " ".join(cmd))
    r = subprocess.run(cmd, env={**os.environ, **(env or {})}, capture_output=True, text=True)
    tail = (r.stdout + r.stderr).strip().splitlines()[-6:]
    for l in tail:
        log("    " + l)
    if r.returncode:
        raise RuntimeError(f"{cmd[1] if len(cmd) > 1 else cmd[0]} failed (exit {r.returncode})")
    return r.stdout


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text())
    # the v2 model in use when this loop was added was trained on 2026 weeks 1-8
    return {"season": SEASON, "processed_week": 0, "trained_through": 8}


def save_state(s):
    STATE.write_text(json.dumps(s, indent=2) + "\n")


def current_model():
    for line in CONFIG.read_text().splitlines():
        m = re.match(r'\s*MODEL\s*=\s*"?([^"#\s]+)"?', line)
        if m:
            return m.group(1)
    return "default"


def set_model(model):
    text = CONFIG.read_text()
    new, n = re.subn(r'(?m)^\s*MODEL\s*=.*$', f'MODEL="{model}"', text)
    CONFIG.write_text(new if n else text.rstrip("\n") + f'\nMODEL="{model}"\n')


def unsloth_key():
    if os.environ.get("UNSLOTH_API_KEY"):
        return os.environ["UNSLOTH_API_KEY"]
    r = subprocess.run(["security", "find-generic-password", "-a", os.environ.get("USER", ""), "-s", "unsloth-decision-api", "-w"],
                       capture_output=True, text=True)
    return r.stdout.strip()


def api(method, path, body=None, timeout=120):
    headers = {"Content-Type": "application/json"}
    key = unsloth_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(UNSLOTH + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Unsloth {method} {path} -> {e.code}: {e.read().decode(errors='replace')[:400]}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Unsloth isn't reachable at {UNSLOTH} ({e.reason}). Open Unsloth Studio.") from None


def last_finished_week():
    import nflreadpy as nfl
    s = nfl.load_schedules([SEASON]).to_pandas()
    s = s[s.game_type == "REG"]
    final = s.groupby("week").home_score.apply(lambda x: x.notna().all())
    if not final.any():
        return 0
    last = int(final[final].index.max())
    if not final.loc[:last].all():
        last = int(final[~final].index.min()) - 1
    return last


def on_ac_power():
    r = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True)
    return "AC Power" in r.stdout


# ------------------------------------------------------------------ steps 1-2: data and gradient boosting
def rebuild(last_wk):
    eval_from = max(2, last_wk - HOLDOUT_WEEKS + 1)
    env = {"EVAL_FROM_WEEK": str(eval_from)}
    for script in ("pull.py", "pull_extra.py", "build.py", "export.py", "make_full_eval.py", "gbm.py"):
        run(PY, script, env=env)
    log(f"data rebuilt: training through week {eval_from - 1}, weeks {eval_from}-{last_wk} held out; gradient boosting retrained")
    return eval_from


# ------------------------------------------------------------------ step 3: fine-tune in Unsloth
def training_phase(text):
    """'running', 'done', 'failed' or 'unknown' from Unsloth's /api/train/status reply (schema-tolerant)."""
    try:
        js = json.loads(text)
    except ValueError:
        return "unknown"
    flat = {}

    def walk(o, prefix=""):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{prefix}{k}".lower() + ".")
        elif not isinstance(o, list):
            flat[prefix.rstrip(".")] = o
    walk(js)
    leaf = {k.split(".")[-1]: v for k, v in flat.items()}
    if leaf.get("error"):                      # Unsloth sets "error" to a message when a run fails
        return "failed"
    for k in ("is_training", "is_running", "training", "running", "active", "is_training_running"):
        if isinstance(leaf.get(k), bool):
            if leaf[k]:
                return "running"
            break
    for k in ("status", "state", "phase", "stage"):
        v = leaf.get(k)
        if isinstance(v, str):
            v = v.lower()
            if any(w in v for w in ("error", "fail", "cancel", "abort", "stop")):
                return "failed"
            if any(w in v for w in ("complet", "finish", "done", "success", "idle")):
                return "done"
            if any(w in v for w in ("train", "run", "load", "prepar", "start", "queue", "progress", "eval", "sav", "init")):
                return "running"
    if any(isinstance(leaf.get(k), bool) for k in ("is_training", "is_running", "training", "running", "active", "is_training_running")):
        return "done"   # an explicit "not training" flag and no status word saying otherwise
    return "unknown"


def train(through_week):
    cfg = json.loads(TRAIN_CONFIG.read_text())
    project = f"startsit-auto-{SEASON}w{through_week:02d}-qwen35-9b"
    cfg["project_name"] = project
    # place fresh copies of the data next to the copies Unsloth already knows (its uploads folder), under new names
    for key, src in (("local_datasets", "startsit_train_decision.jsonl"), ("local_eval_datasets", "startsit_eval_decision.jsonl")):
        old = Path(cfg[key][0])
        new = old.parent / f"{uuid.uuid4().hex}_{src}"
        new.write_bytes((ROOT / src).read_bytes())
        cfg[key] = [str(new)]
    cfg["start_request_id"] = "startsit-auto-" + uuid.uuid4().hex[:12]

    LOCK.write_text(str(int(time.time())))      # worker/check.sh pauses scoring while this file exists
    try:
        reply = api("POST", "/api/train/start", cfg)
        log(f"training started ({project}): {reply[:300]}")
        seen_running, t0, last, run_id = False, time.time(), "", None
        find_run = re.compile(re.escape(project) + r"_(\d{9,})")
        time.sleep(120)
        while time.time() - t0 < MAX_TRAIN_HOURS * 3600:
            last = api("GET", "/api/train/status")
            m = find_run.search(last)          # details.output_dir names the run while it is going; remember it
            run_id = m.group(1) if m else run_id
            phase = training_phase(last)
            if phase == "running":
                seen_running = True
            elif phase == "failed":
                raise RuntimeError(f"Unsloth reports the run failed: {last[:600]}")
            elif phase == "done" and (seen_running or time.time() - t0 > 600):
                break
            elif phase == "unknown":
                raise RuntimeError(f"Can't read Unsloth's training status, so stopping here (the run may still be going in Unsloth): {last[:800]}")
            time.sleep(120)
        else:
            raise RuntimeError(f"training still not finished after {MAX_TRAIN_HOURS} hours")
        log(f"training finished after {(time.time() - t0) / 3600:.1f} h")
    finally:
        LOCK.unlink(missing_ok=True)

    if not run_id:
        raise RuntimeError("Training finished but Unsloth's status doesn't name the new run, so I can't test it. "
                           f"Status was: {last[:800]}")
    base = cfg["model_name"].replace("/", "_")
    return f"clef-ft:{base}__project-{project}_{run_id}"


# ------------------------------------------------------------------ steps 4-5: test, then switch or keep
def evaluate(model):
    out = ROOT / f"eval_auto_{re.sub(r'[^A-Za-z0-9_-]', '_', model)[-40:]}.csv"
    out.unlink(missing_ok=True)
    key = unsloth_key()
    run(PY, "eval_api.py", "--model", model, "--file", "startsit_eval_full_api.jsonl", "--out", str(out),
        env={"UNSLOTH_API_KEY": key} if key else None)
    rows = list(csv.DictReader(open(out)))
    p = [float(r["p_start"]) for r in rows]
    gold = [r["gold"] == "START" for r in rows]
    groups = {}
    for i, r in enumerate(rows):
        groups.setdefault((r["season"], r["week"], r["position"]), []).append(i)
    call = [False] * len(rows)
    for (_, _, pos), idx in groups.items():
        for k, i in enumerate(sorted(idx, key=lambda i: -p[i]), 1):
            call[i] = k <= CUT[pos]
    acc = sum(c == g for c, g in zip(call, gold)) / len(rows)
    pos_p, neg_p = [x for x, g in zip(p, gold) if g], sorted(x for x, g in zip(p, gold) if not g)
    import bisect
    auc = sum(bisect.bisect_left(neg_p, x) + 0.5 * (bisect.bisect_right(neg_p, x) - bisect.bisect_left(neg_p, x))
              for x in pos_p) / len(pos_p) / len(neg_p) if pos_p and neg_p else float("nan")
    return {"model": model, "players": len(rows), "accuracy": round(acc, 4), "auc": round(auc, 4)}


def test_and_switch(candidate, state, through_week):
    current = current_model()
    new, old = evaluate(candidate), evaluate(current)
    log(f"held-out test, {new['players']} players:  new  accuracy {new['accuracy']:.1%}  AUC {new['auc']:.3f}")
    log(f"                                  current  accuracy {old['accuracy']:.1%}  AUC {old['auc']:.3f}")
    better = (not math.isnan(new["auc"])) and new["auc"] >= old["auc"] and new["accuracy"] >= old["accuracy"] - 0.01
    state.setdefault("history", []).append({"at": datetime.now().isoformat(timespec="seconds"), "through_week": through_week,
                                            "new": new, "current": old, "switched": better})
    state["trained_through"] = through_week   # either way, wait for 4 more weeks of data before trying again
    if better:
        set_model(candidate)
        log(f"switched to {candidate}; the website's scores update on the worker's next check")
    else:
        log(f"kept {current}: the new model didn't test at least as well")
    save_state(state)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", action="store_true", help="rebuild the data and fine-tune tonight, whatever the schedule says")
    ap.add_argument("--data-only", action="store_true", help="rebuild the data and gradient boosting; no fine-tuning")
    ap.add_argument("--test", metavar="MODEL", help="skip training: test this finished Unsloth model against the current one")
    args = ap.parse_args()

    state = load_state()
    last_wk = last_finished_week()
    through = max(1, last_wk - HOLDOUT_WEEKS)                 # last week of training data (see rebuild)
    new_week = last_wk > state.get("processed_week", 0)
    due = through >= state.get("trained_through", 0) + RETRAIN_EVERY
    if not (new_week or due or args.now or args.test):
        return                                                # the usual night: nothing new

    if new_week or args.now:
        rebuild(last_wk)
        state["processed_week"] = last_wk
        save_state(state)
    if args.data_only:
        return
    if args.test:
        return test_and_switch(args.test, state, through)
    if not (due or args.now):
        log(f"fine-tuning not due yet (current model trained through week {state.get('trained_through')}; "
            f"next once training data reaches week {state.get('trained_through', 0) + RETRAIN_EVERY})")
        return
    if not args.now:
        if datetime.now().weekday() not in (1, 2):            # Tue, Wed: no games, so the Mac is free overnight
            log("fine-tuning is due; waiting for a Tuesday or Wednesday night")
            return
        if not on_ac_power():
            log("fine-tuning is due but the Mac is on battery; will try again tomorrow night")
            return
    if state.get("processed_week") != last_wk:
        rebuild(last_wk)
        state["processed_week"] = last_wk
        save_state(state)
    candidate = train(through)
    log(f"new model: {candidate}")
    test_and_switch(candidate, state, through)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"STOPPED: {e}")
        LOCK.unlink(missing_ok=True)
        sys.exit(1)
