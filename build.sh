#!/bin/bash
# Build BiochemSync.app. Safe to re-run.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/resources"
BUILD="$HERE/build"
APP="$BUILD/BiochemSync.app"
INSTALL_DIR="${INSTALL_DIR:-/Applications}"

echo "==> compiling"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

swiftc -O -o "$APP/Contents/MacOS/BiochemSync" \
  "$SRC/Sync.swift" \
  -framework Cocoa -framework EventKit

echo "==> resources"
cp "$SRC/parse_schedule.py" "$SRC/fetch_schedule.py" "$SRC/codes.json" \
   "$SRC/config.json" "$APP/Contents/Resources/"
chmod +x "$APP/Contents/Resources/"*.py

echo "==> icon"
if [ ! -f "$SRC/icon.png" ]; then
  python3 "$SRC/mkicon.py" "$SRC/icon.png"
fi
ICONSET="$BUILD/BiochemSync.iconset"
rm -rf "$ICONSET" && mkdir -p "$ICONSET"
for s in 16 32 64 128 256 512 1024; do
  sips -z $s $s "$SRC/icon.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
done
sips -z 32 32   "$SRC/icon.png" --out "$ICONSET/icon_16x16@2x.png" >/dev/null
sips -z 64 64   "$SRC/icon.png" --out "$ICONSET/icon_32x32@2x.png" >/dev/null
sips -z 256 256 "$SRC/icon.png" --out "$ICONSET/icon_128x128@2x.png" >/dev/null
sips -z 512 512 "$SRC/icon.png" --out "$ICONSET/icon_256x256@2x.png" >/dev/null
sips -z 1024 1024 "$SRC/icon.png" --out "$ICONSET/icon_512x512@2x.png" >/dev/null
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

echo "==> Info.plist"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>BiochemSync</string>
  <key>CFBundleIdentifier</key><string>ca.uhn.biochemsync</string>
  <key>CFBundleName</key><string>BiochemSync</string>
  <key>CFBundleDisplayName</key><string>Biochem Sync</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>LSUIElement</key><true/>
  <key>NSCalendarsFullAccessUsageDescription</key>
  <string>Biochem Sync adds your bench shifts to the calendar you chose, and removes events it created earlier that are no longer on the schedule.</string>
  <key>NSCalendarsUsageDescription</key>
  <string>Biochem Sync adds your bench shifts to your calendar.</string>
  <key>NSAppleEventsUsageDescription</key>
  <string>Biochem Sync opens your browser to download the schedule and shows a notification when it finishes.</string>
</dict>
</plist>
PLIST

echo "==> signing (ad-hoc)"
codesign --force --deep --sign - --identifier ca.uhn.biochemsync "$APP" 2>&1 | sed 's/^/    /'

echo "==> installing to $INSTALL_DIR"
if [ -w "$INSTALL_DIR" ]; then
  rm -rf "$INSTALL_DIR/BiochemSync.app"
  cp -R "$APP" "$INSTALL_DIR/BiochemSync.app"
else
  echo "    $INSTALL_DIR not writable; app left in $APP"
fi

echo
echo "Built: $APP"
[ -d "$INSTALL_DIR/BiochemSync.app" ] && echo "Installed: $INSTALL_DIR/BiochemSync.app"
