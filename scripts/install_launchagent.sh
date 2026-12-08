#!/usr/bin/env bash
# Starts HealthDash at login so the inbox watcher keeps importing in the background.
# Undo with: launchctl unload ~/Library/LaunchAgents/com.jascui.healthdash.plist && rm that file
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.jascui.healthdash.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/HealthDash"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.jascui.healthdash</string>
  <key>ProgramArguments</key><array>
    <string>$REPO/.venv/bin/healthdash</string><string>serve</string><string>--no-browser</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/HealthDash/healthdash.log</string>
  <key>StandardErrorPath</key><string>$HOME/HealthDash/healthdash.log</string>
</dict></plist>
PL
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "HealthDash will now run at login: http://127.0.0.1:8765"
