#!/usr/bin/env bash
# One command for the fantasy start/sit model.
#
#   bash startsit.sh              this week's START/SIT calls for your Sleeper team(s)
#   bash startsit.sh web          the website: sign in with your Sleeper username, see your lineup, press Analyze
#   bash startsit.sh publish      refresh the scores the public website shows (run it when injury news changes)
#   bash startsit.sh week 14      a specific week
#   bash startsit.sh all          every fantasy-relevant player, not just yours
#   bash startsit.sh compare      gradient boosting vs your Unsloth model vs a blend, on the held-out weeks
#   bash startsit.sh cards        print this week's player cards without calling the model
#   bash startsit.sh eval         accuracy on 300 held-out players from 2026 weeks 9+ (eval full: all 596)
#   bash startsit.sh rebuild      refresh the data with the latest finished weeks and retrain gradient boosting
#   bash startsit.sh key          save or replace your Unsloth API token
#   bash startsit.sh setup        (re)do setup: Python packages, Sleeper username, API key
#
# Settings live in config.env next to this script. Your API key stays in the macOS Keychain.
set -euo pipefail
cd "$(dirname "$0")"

CONFIG=config.env
KEY_SERVICE=unsloth-decision-api
DEFAULT_MODEL="default"   # = whichever model you last sent with Train > Use in Decision API

say() { printf '%s\n' "$*" >&2; }

load_config() {
  SLEEPER_USER=""; MODEL="$DEFAULT_MODEL"; RANKER="blend"; UNSLOTH_URL="http://localhost:8888/v1/systemone"
  # shellcheck disable=SC1090
  [ -f "$CONFIG" ] && . "./$CONFIG"
  MODEL="${MODEL_OVERRIDE:-$MODEL}"; RANKER="${RANKER_OVERRIDE:-$RANKER}"
  export UNSLOTH_URL
}

save_config() {
  cat > "$CONFIG" <<EOF
# start/sit settings: edit freely
SLEEPER_USER="$SLEEPER_USER"
# "default" = the model you last sent with Train > Use in Decision API. Or put a specific clef-ft:... id here.
MODEL="$MODEL"
UNSLOTH_URL="$UNSLOTH_URL"
# who ranks your players: blend (Unsloth model + gradient boosting, averaged), llm (Unsloth model only) or gbm (no Unsloth)
RANKER="$RANKER"
EOF
}

find_python() {
  for p in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}

setup() {
  load_config
  if [ ! -x .venv/bin/python ]; then
    PY=$(find_python) || { say "Need Python 3.10 or newer. Install it with:  brew install python@3.12"; exit 1; }
    say "Creating a Python environment with $PY..."
    "$PY" -m venv .venv
  fi
  say "Installing packages (first time takes a minute)..."
  .venv/bin/python -m pip install -q --upgrade pip
  .venv/bin/python -m pip install -q nflreadpy pandas pyarrow polars certifi scikit-learn

  if [ -z "$SLEEPER_USER" ] || [ "${1:-}" = "--ask" ]; then
    read -r -p "Your Sleeper username (Sleeper app > Profile): " SLEEPER_USER
  fi
  save_config

  if command -v security >/dev/null 2>&1; then
    if security find-generic-password -a "$USER" -s "$KEY_SERVICE" -w >/dev/null 2>&1; then
      say "Decision API key: already saved in Keychain."
    else
      read -r -p "Does your Unsloth Decision API need a key? (y = paste it now / n = keyless localhost) [y/n]: " yn
      if [ "${yn:-n}" = "y" ]; then
        say "Paste the key from Unsloth: Settings > API > Decision API > Access tokens (input is hidden):"
        security add-generic-password -U -a "$USER" -s "$KEY_SERVICE" -w
        say "Saved to Keychain."
      fi
    fi
  fi
  check_api || true
  say "Setup done."
}

load_key() {
  if [ -z "${UNSLOTH_API_KEY:-}" ] && command -v security >/dev/null 2>&1; then
    UNSLOTH_API_KEY=$(security find-generic-password -a "$USER" -s "$KEY_SERVICE" -w 2>/dev/null || true)
  fi
  [ -n "${UNSLOTH_API_KEY:-}" ] && export UNSLOTH_API_KEY
  return 0
}

check_api() {
  load_config; load_key
  local auth=()
  [ -n "${UNSLOTH_API_KEY:-}" ] && auth=(-H "Authorization: Bearer $UNSLOTH_API_KEY")
  local body='{"model":"'"$MODEL"'","state":"ping","questions":{"ok":{"type":"noul","instructions":"Is this a test?"}}}'
  local code resp
  resp=$(mktemp)
  code=$(curl -s -o "$resp" -w '%{http_code}' -m 120 ${auth[@]+"${auth[@]}"} \
         -H 'Content-Type: application/json' -d "$body" "$UNSLOTH_URL") || true
  code="${code:-000}"
  case "$code" in
    200) say "Decision API: OK (model $MODEL)"; rm -f "$resp"; return 0 ;;
    000) say "Decision API: can't connect to $UNSLOTH_URL. Open Unsloth Studio and turn on Settings > API > Decision API > Serve requests." ;;
    401|403)
      if [ -n "${UNSLOTH_API_KEY:-}" ]; then
        say "Decision API: your saved key was rejected (HTTP $code). Create a new one in Unsloth (Settings > API > Decision API > Access tokens), then run:  bash startsit.sh key"
      else
        say "Decision API: Unsloth wants a key (HTTP $code). Either turn on Settings > API > Keyless API access > Chat and inference, or create a token there and run:  bash startsit.sh key"
      fi
      say "  Unsloth said: $(head -c 200 "$resp")" ;;
    409) say "Decision API: another model is loaded. In Unsloth, go to Chat and Unload it, then try again."
         say "  Unsloth said: $(head -c 300 "$resp")" ;;
    *) say "Decision API: HTTP $code: $(head -c 300 "$resp")" ;;
  esac
  rm -f "$resp"
  return 1
}

need_setup() { [ -x .venv/bin/python ] && [ -f "$CONFIG" ] || setup; load_config; load_key; }

cmd="${1:-week}"; shift || true
case "$cmd" in
  setup)   setup --ask ;;
  key)
    say "Paste the token from Unsloth: Settings > API > Decision API > Access tokens (input is hidden):"
    security add-generic-password -U -a "$USER" -s "$KEY_SERVICE" -w
    say "Saved to Keychain."; check_api ;;
  check)   check_api ;;
  week)
    need_setup
    wk=(); if [[ "${1:-}" =~ ^[0-9]+$ ]]; then wk=(--week "$1"); shift; fi
    [ "$RANKER" = "gbm" ] || check_api || exit 1
    .venv/bin/python live.py --user "$SLEEPER_USER" --model "$MODEL" --ranker "$RANKER" ${wk[@]+"${wk[@]}"} "$@" ;;
  all)
    need_setup
    wk=(); if [[ "${1:-}" =~ ^[0-9]+$ ]]; then wk=(--week "$1"); shift; fi
    [ "$RANKER" = "gbm" ] || check_api || exit 1
    .venv/bin/python live.py --all --model "$MODEL" --ranker "$RANKER" ${wk[@]+"${wk[@]}"} "$@" ;;
  cards)
    need_setup
    wk=(); if [[ "${1:-}" =~ ^[0-9]+$ ]]; then wk=(--week "$1"); shift; fi
    .venv/bin/python live.py --user "$SLEEPER_USER" --dry-run ${wk[@]+"${wk[@]}"} "$@" ;;
  eval)
    need_setup
    check_api || exit 1
    tag=$(echo "$MODEL" | tr -c 'A-Za-z0-9_-' '_' | tail -c 40)
    if [ "${1:-}" = "full" ]; then
      shift
      [ -f startsit_eval_full_api.jsonl ] || .venv/bin/python make_full_eval.py
      rm -f "eval_full_predictions_$tag.csv"   # start fresh: "default" may now be a different model
      .venv/bin/python eval_api.py --model "$MODEL" --file startsit_eval_full_api.jsonl --out "eval_full_predictions_$tag.csv" "$@"
    else
      rm -f "eval_predictions_$tag.csv"
      .venv/bin/python eval_api.py --model "$MODEL" --out "eval_predictions_$tag.csv" "$@"
    fi ;;
  rebuild)
    need_setup
    .venv/bin/python pull.py && .venv/bin/python pull_extra.py && .venv/bin/python build.py && .venv/bin/python export.py && .venv/bin/python make_full_eval.py && .venv/bin/python gbm.py ;;
  web)
    need_setup
    exec .venv/bin/python web/server.py ;;
  publish)
    need_setup
    r="$RANKER"
    if [ "$r" != "gbm" ] && ! check_api; then say "Publishing with gradient boosting alone."; r=gbm; fi
    .venv/bin/python publish.py --ranker "$r" --model "$MODEL" "$@" ;;
  compare)
    need_setup
    .venv/bin/python compare.py "$@" ;;
  help|-h|--help)
    sed -n '2,16p' "$0" ;;
  *)
    say "Unknown command '$cmd'. Try: bash startsit.sh help"; exit 1 ;;
esac
