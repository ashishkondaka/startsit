"""Laptop worker: score pending player cards with the local decision model and save the results.

Runs on your Mac (check.sh starts it when cards are waiting; launchd runs check.sh every 15 minutes). Each run:
  1. reports a heartbeat so the website can show whether the model is online
  2. pulls cards that have no prediction yet, or whose card changed since it was scored
  3. sends each to Unsloth's Decision API and writes P(START) and tier back to Supabase
If Unsloth isn't serving, it records that and exits quietly; the cards wait for the next run.

Secrets come from the macOS Keychain (install.sh saves them) or the environment:
  SUPABASE_URL, SUPABASE_SECRET_KEY, UNSLOTH_API_KEY (optional). The model comes from MODEL or config.env.
"""
import argparse, json, os, platform, re, subprocess, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone

from decision_api import decide, DecisionAPIError, DEFAULT_URL

KEYCHAIN = {"SUPABASE_URL": "startsit-supabase-url", "SUPABASE_SECRET_KEY": "startsit-supabase-secret",
            "UNSLOTH_API_KEY": "unsloth-decision-api"}


def secret(name):
    if os.environ.get(name):
        return os.environ[name]
    if platform.system() == "Darwin":
        try:
            return subprocess.run(["security", "find-generic-password", "-a", os.environ.get("USER", ""), "-s", KEYCHAIN[name], "-w"],
                                  capture_output=True, text=True, check=True).stdout.strip()
        except subprocess.CalledProcessError:
            return None
    return None


class Supabase:
    def __init__(self, url, key):
        self.url, self.key = url.rstrip("/"), key

    def req(self, method, path, body=None, params="", prefer=None):
        h = {"apikey": self.key, "Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        if prefer:
            h["Prefer"] = prefer
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(f"{self.url}/rest/v1/{path}{params}", data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                t = resp.read().decode()
                return json.loads(t) if t else None
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Supabase {e.code}: {e.read().decode(errors='replace')[:300]}") from None

    def upsert(self, table, rows, on):
        return self.req("POST", table, rows, f"?on_conflict={on}", "resolution=merge-duplicates,return=minimal")


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def configured_model():
    """The model to ask: $MODEL, else MODEL= in the start/sit config.env (the folder above, or local/), else
    "default" (whichever run you last sent with Train > Use in Decision API in Unsloth Studio).
    Reading config.env keeps the website on the same model as `bash startsit.sh`."""
    if os.environ.get("MODEL"):
        return os.environ["MODEL"]
    here = os.path.dirname(os.path.abspath(__file__))
    for rel in ("../config.env", "../local/config.env"):
        try:
            for line in open(os.path.join(here, rel)):
                m = re.match(r'\s*MODEL\s*=\s*"?([^"#\s]+)"?', line)
                if m:
                    return m.group(1)
        except OSError:
            pass
    return "default"


def card_format():
    """Which card text the model was trained on: CARD_FORMAT in config.env (retrain.py sets it to 3 when a model
    trained on cards with outside opinions takes over, 4 for cards with every practice day). Default 2."""
    if os.environ.get("CARD_FORMAT"):
        return os.environ["CARD_FORMAT"].strip()
    here = os.path.dirname(os.path.abspath(__file__))
    for rel in ("../config.env", "../local/config.env"):
        try:
            for line in open(os.path.join(here, rel)):
                m = re.match(r'\s*CARD_FORMAT\s*=\s*"?(\d+)"?', line)
                if m:
                    return m.group(1)
        except OSError:
            pass
    return "2"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=1000, help="max cards per run")
    ap.add_argument("--include-started", action="store_true", help="also score games that already kicked off")
    args = ap.parse_args()

    url, key = secret("SUPABASE_URL"), secret("SUPABASE_SECRET_KEY")
    if not url or not key:
        sys.exit("Missing Supabase settings. Run: bash install.sh")
    db = Supabase(url, key)
    model = configured_model()
    unsloth_key = secret("UNSLOTH_API_KEY")
    worker_name = platform.node() or "laptop"

    def heartbeat(message, scored=None):
        try:
            db.upsert("worker_status", [{"worker": worker_name, "model": model, "last_seen": datetime.now(timezone.utc).isoformat(),
                                         "last_scored": scored, "message": message}], "worker")
        except Exception as e:
            log(f"heartbeat failed: {e}")

    # recorded first: pending_cards also lists cards scored by a different model than this one,
    # so switching models rescores every upcoming game automatically
    heartbeat("starting")

    fmt = card_format()
    text_col = {"3": "state_v3", "4": "state_v4"}.get(fmt)
    params = (f"?select=season,week,sleeper_id,name,state,state_hash,kickoff{',' + text_col if text_col else ''}"
              # a manual run also re-scores games already played: newest first, so upcoming games never wait behind them
              + ("&order=kickoff.desc" if args.include_started else "&order=kickoff.asc"))
    if not args.include_started:
        params += f"&kickoff=gt.{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}"
    pending = db.req("GET", "pending_cards", params=params + f"&limit={args.limit}") or []
    if not pending:
        heartbeat("idle: nothing to score", 0)
        log("nothing to score")
        return

    log(f"{len(pending)} cards to score with model '{model}' (card format {fmt if text_col else '2'})")
    done, t0, batch = 0, time.time(), []
    for c in pending:
        try:
            p, tier = decide((c.get(text_col) if text_col else None) or c["state"], model=model, key=unsloth_key)
        except DecisionAPIError as e:
            reason = {0: "Unsloth isn't running or Decision API is off", 401: "Unsloth rejected the API key",
                      409: "another model is loaded in Unsloth"}.get(e.code, str(e))
            if batch:
                db.upsert("predictions", batch, "season,week,sleeper_id")
                done += len(batch)
            heartbeat(f"waiting: {reason}", done)
            log(f"stopped after {done}: {reason}")
            if e.code not in (0, 401):
                log(f"  Unsloth said: {str(e)[:400]}")   # the exact reply, so a 409 can be told apart
            return
        batch.append({"season": c["season"], "week": c["week"], "sleeper_id": c["sleeper_id"], "state_hash": c["state_hash"],
                      "model": model, "p_start": round(p, 4), "tier": None if tier is None else round(tier, 3),
                      "predicted_at": datetime.now(timezone.utc).isoformat()})
        if len(batch) >= 25:
            db.upsert("predictions", batch, "season,week,sleeper_id")
            done += len(batch)
            batch = []
            heartbeat(f"scoring: {done}/{len(pending)}", done)
    if batch:
        db.upsert("predictions", batch, "season,week,sleeper_id")
        done += len(batch)
    heartbeat(f"idle: scored {done} cards in {time.time() - t0:.0f}s", done)
    log(f"scored {done} cards in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
