#!/bin/bash
# What happens when you double-click HealthDash.app:
#   1. If the dashboard is already running, just open it in the browser.
#   2. If not, start it quietly in the background first, then open it.
# It keeps running until you restart or log out of the Mac.

ADDRESS="http://127.0.0.1:8765"
REPO="REPO_FOLDER"          # filled in by make_mac_app.sh
LOG="$HOME/HealthDash/healthdash.log"

if ! curl --silent --output /dev/null "$ADDRESS"; then
    mkdir -p "$HOME/HealthDash"
    nohup "$REPO/.venv/bin/healthdash" serve --no-browser >> "$LOG" 2>&1 &
    # Wait up to 30 seconds for it to start.
    for attempt in $(seq 1 60); do
        if curl --silent --output /dev/null "$ADDRESS"; then
            break
        fi
        sleep 0.5
    done
fi

if curl --silent --output /dev/null "$ADDRESS"; then
    open "$ADDRESS"
else
    osascript -e 'display alert "HealthDash didn'"'"'t start" message "The details are in the file HealthDash/healthdash.log in your home folder."'
fi
