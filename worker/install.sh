#!/usr/bin/env bash
# Install the start/sit laptop worker on macOS.
#   bash install.sh            save secrets to Keychain and start the worker: a light check every 15 minutes
#                              scores new cards as soon as they appear (see check.sh)
#   bash install.sh run        run one pass now, in this window
#   bash install.sh status     show the worker's recent log
#   bash install.sh uninstall  stop the worker
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"
LABEL="com.startsit.worker"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$DIR/worker.log"

kc_set() { security add-generic-password -U -a "$USER" -s "$1" -w "$2"; }
kc_has() { security find-generic-password -a "$USER" -s "$1" -w >/dev/null 2>&1; }

case "${1:-install}" in
  run)       exec /usr/bin/python3 worker.py --include-started ;;
  status)    launchctl list | grep "$LABEL" || echo "worker not loaded"; tail -n 20 "$LOG" 2>/dev/null || echo "no log yet" ;;
  uninstall) launchctl unload "$PLIST" 2>/dev/null || true; rm -f "$PLIST"; echo "worker stopped" ;;
  install)
    if ! kc_has startsit-supabase-url; then
      read -r -p "Supabase project URL (https://<ref>.supabase.co): " u
      kc_set startsit-supabase-url "$u"
    fi
    if ! kc_has startsit-supabase-secret; then
      echo "Paste the Supabase SECRET key (Project Settings > API Keys > Secret keys; input hidden):"
      read -r -s k; echo
      kc_set startsit-supabase-secret "$k"
    fi
    kc_has unsloth-decision-api || echo "Note: no Unsloth key in Keychain. If your Decision API needs one: cd ~/Projects/startsit && bash startsit.sh key"
    mkdir -p "$HOME/Library/LaunchAgents"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$DIR/check.sh</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StartInterval</key><integer>900</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict></plist>
EOF
    launchctl unload "$PLIST" 2>/dev/null || true
    launchctl load "$PLIST"
    echo "Worker installed: it checks for new cards every 15 minutes while you're logged in and scores them when Unsloth is serving. Log: $LOG"
    ;;
  *) echo "usage: bash install.sh [install|run|status|uninstall]"; exit 1 ;;
esac
