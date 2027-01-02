#!/bin/bash
# Builds "WiFi Talk Desktop/mac/dist/WiFi Talk.app" for Apple silicon and Intel with the Swift compiler alone (Xcode or its command line
# tools), signed ad hoc: there is no paid Apple certificate, so users take the Open Anyway step once.
set -euo pipefail
cd "$(dirname "$0")"
app="dist/WiFi Talk.app"
rm -rf dist build
mkdir -p build "$app/Contents/MacOS" "$app/Contents/Resources"
for arch in arm64 x86_64; do
  swiftc -O -swift-version 5 -target "$arch-apple-macos14.4" WiFiTalk.swift -o "build/$arch"
done
lipo -create build/arm64 build/x86_64 -output "$app/Contents/MacOS/WiFiTalk"
cp Info.plist "$app/Contents/Info.plist"
python3 ../../ci/version_guard.py number "$app/Contents/Info.plist"
cp WiFiTalk.icns menu.png "$app/Contents/Resources/"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
if [ "${1:-}" = dmg ]; then
  mkdir build/dmg
  ditto "$app" "build/dmg/WiFi Talk.app"
  ln -s /Applications build/dmg/Applications
  hdiutil create -volname "WiFi Talk" -srcfolder build/dmg -ov -format UDZO dist/WiFiTalk-Mac.dmg
  (cd dist && shasum -a 256 WiFiTalk-Mac.dmg > WiFiTalk-Mac.dmg.sha256)
fi
