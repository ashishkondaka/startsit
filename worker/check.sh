#!/bin/bash
# Light check the LaunchAgent runs every 15 minutes. It starts the real worker (worker.py) only when
#   - there are cards waiting for a score and Unsloth's Decision API is answering, or
#   - the last full run was over 110 minutes ago (keeps the site's "model online" status fresh).
# Otherwise it exits after one small request to Supabase and one to localhost: no Python, no model calls.
# It does nothing at all while a fine-tuning run is in progress.
set -u
cd "$(dirname "$0")"
STAMP=.last_run
UNSLOTH_URL="${UNSLOTH_URL:-http://localhost:8888/v1/systemone}"

kc() { security find-generic-password -a "$USER" -s "$1" -w 2>/dev/null; }

# a fine-tuning run is using the Mac (local/retrain.py): leave Unsloth alone until it finishes
for lock in ../.training ../local/.training; do
  if [ -f "$lock" ] && [ $(( $(date +%s) - $(stat -f %m "$lock") )) -lt 61200 ]; then exit 0; fi
done

age=999999
[ -f "$STAMP" ] && age=$(( $(date +%s) - $(stat -f %m "$STAMP") ))

pending=0
url=$(kc startsit-supabase-url); key=$(kc startsit-supabase-secret)
if [ -n "$url" ] && [ -n "$key" ]; then
  now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  body=$(curl -s --max-time 15 "$url/rest/v1/pending_cards?select=sleeper_id&kickoff=gt.$now&limit=1" \
    -H "apikey: $key" -H "Authorization: Bearer $key") || body=""
  case "$body" in *sleeper_id*) pending=1 ;; esac
fi

up=0
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$UNSLOTH_URL") || code=000
[ "$code" != "000" ] && up=1

if { [ $pending = 1 ] && [ $up = 1 ]; } || [ "$age" -ge 6600 ]; then
  echo "$(date '+%F %T') check: pending=$pending unsloth=$up last_run=${age}s ago -> running worker"
  touch "$STAMP"
  exec /usr/bin/python3 worker.py
fi
