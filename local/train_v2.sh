#!/usr/bin/env bash
# Start the v2 start/sit model in Unsloth Studio's Decision mode.
# Config: train_v2_decision.json (v1's Decision-mode settings, full v2 data, 3% warmup).
#   bash train_v2.sh          start the run
#   bash train_v2.sh status   show the current training status
set -euo pipefail
cd "$(dirname "$0")"
URL="http://127.0.0.1:8888"
KEY="${UNSLOTH_API_KEY:-$(security find-generic-password -a "$USER" -s unsloth-decision-api -w 2>/dev/null || true)}"
[ -n "$KEY" ] || { echo "No Unsloth API key: run 'bash startsit.sh' setup or export UNSLOTH_API_KEY." >&2; exit 1; }
if [ "${1:-}" = status ]; then
  curl -sS -H "Authorization: Bearer $KEY" "$URL/api/train/status"; echo; exit 0
fi
body=$(python3 -c 'import json,uuid,sys; c=json.load(open("train_v2_decision.json")); c["start_request_id"]="startsit-v2-"+uuid.uuid4().hex[:12]; print(json.dumps(c))')
curl -sS -X POST "$URL/api/train/start" -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" --data-binary "$body"; echo
