#!/usr/bin/env bash
# Keeps the start/sit models current without you. See retrain.py for what it does.
#   bash retrain.sh install     run the check every night at 11pm (most nights it does nothing)
#   bash retrain.sh             run the check now (same as the nightly one)
#   bash retrain.sh now         rebuild the data and fine-tune tonight, whatever the schedule says (takes hours)
#   bash retrain.sh data        rebuild the data and gradient boosting only (a few minutes)
#   bash retrain.sh test MODEL  test a finished Unsloth model against the current one, switch if it's as good
#   bash retrain.sh status      schedule, current model and the last log lines
#   bash retrain.sh uninstall   stop the nightly check
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"
LABEL="com.startsit.retrain"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
[ -x .venv/bin/python ] || { echo "Run 'bash startsit.sh setup' first."; exit 1; }
go() { exec caffeinate -is .venv/bin/python retrain.py "$@"; }   # keep the Mac awake while it works

case "${1:-check}" in
  check) go ;;
  now)   go --now ;;
  data)  go --data-only --now ;;
  test)  [ -n "${2:-}" ] || { echo "usage: bash retrain.sh test <model id>"; exit 1; }; go --test "$2" ;;
  status)
    launchctl list | grep "$LABEL" || echo "nightly check not installed (bash retrain.sh install)"
    grep -E '^MODEL=' config.env || true
    [ -f retrain_state.json ] && cat retrain_state.json
    tail -n 15 retrain.log 2>/dev/null || echo "no log yet" ;;
  uninstall) launchctl unload "$PLIST" 2>/dev/null || true; rm -f "$PLIST"; echo "nightly check stopped" ;;
  install)
    mkdir -p "$HOME/Library/LaunchAgents"
    cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$DIR/retrain.sh</string><string>check</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>23</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$DIR/retrain.out</string>
  <key>StandardErrorPath</key><string>$DIR/retrain.out</string>
</dict></plist>
PL
    launchctl unload "$PLIST" 2>/dev/null || true
    launchctl load "$PLIST"
    echo "Installed: checks every night at 11pm (or when the Mac next wakes). Log: $DIR/retrain.log" ;;
  *) sed -n '2,10p' "$0"; exit 1 ;;
esac
