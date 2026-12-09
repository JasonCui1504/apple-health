#!/usr/bin/env bash
# Makes HealthDash.app in your Applications folder.
# Double-click it (or find it with Cmd+Space) to open your side of the dashboard.
# Run it again any time; it just replaces the app. Delete the app to undo.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
APP="$HOME/Applications/HealthDash.app"

if [ ! -x "$REPO/.venv/bin/healthdash" ]; then
    echo "Run 'make setup' first."
    exit 1
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

# The program inside the app: the launcher, pointed at this folder.
sed "s|REPO_FOLDER|$REPO|" "$REPO/scripts/app/launcher.sh" > "$APP/Contents/MacOS/HealthDash"
chmod +x "$APP/Contents/MacOS/HealthDash"

# The icon: macOS wants one picture at several sizes, packed into an .icns file.
if command -v iconutil > /dev/null && command -v sips > /dev/null; then
    ICONS="$(mktemp -d)/HealthDash.iconset"
    mkdir -p "$ICONS"
    for size in 16 32 128 256 512; do
        sips -z $size $size "$REPO/scripts/app/icon.png" --out "$ICONS/icon_${size}x${size}.png" > /dev/null
        double=$((size * 2))
        sips -z $double $double "$REPO/scripts/app/icon.png" --out "$ICONS/icon_${size}x${size}@2x.png" > /dev/null
    done
    iconutil -c icns "$ICONS" -o "$APP/Contents/Resources/HealthDash.icns"
fi

# The app's name card, which macOS reads.
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>HealthDash</string>
  <key>CFBundleDisplayName</key><string>HealthDash</string>
  <key>CFBundleIdentifier</key><string>com.jascui.healthdash.launcher</string>
  <key>CFBundleExecutable</key><string>HealthDash</string>
  <key>CFBundleIconFile</key><string>HealthDash</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
</dict></plist>
PLIST

touch "$APP"   # tells Finder to pick up the new icon
echo "Made $APP"
echo "Open it with Cmd+Space, type HealthDash, press Enter. Drag it to the Dock to keep it handy."
