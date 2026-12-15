#!/usr/bin/env bash
# Stops every running copy of HealthDash (from the Dock app, the login item, or `make run`)
# and starts it again, so it uses the latest code. Run it after `git pull`.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.jascui.healthdash.plist"
ADDRESS="http://127.0.0.1:8765"

launchctl unload "$PLIST" 2>/dev/null
pkill -f "healthdash serve" 2>/dev/null
for attempt in $(seq 1 20); do
    curl --silent --output /dev/null "$ADDRESS" || break
    sleep 0.5
done

if [ -f "$PLIST" ]; then
    launchctl load "$PLIST"            # the login item starts it again
else
    mkdir -p "$HOME/HealthDash"
    nohup "$REPO/.venv/bin/healthdash" serve --no-browser >> "$HOME/HealthDash/healthdash.log" 2>&1 &
fi
for attempt in $(seq 1 60); do
    if curl --silent --output /dev/null "$ADDRESS"; then
        echo "HealthDash restarted: $ADDRESS"
        exit 0
    fi
    sleep 0.5
done
echo "HealthDash didn't start. The details are in ~/HealthDash/healthdash.log"
exit 1
