#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
app=VioletLab.app
mkdir -p "$app/Contents/MacOS"
cp mac/Info.plist "$app/Contents/Info.plist"
/usr/bin/clang -fobjc-arc -framework AppKit -O2 -Wall -Wextra -Werror \
    mac/Launcher.m -o "$app/Contents/MacOS/VioletLab"
/usr/bin/codesign --force --sign - "$app"
/usr/bin/codesign --verify --strict "$app"
"$app/Contents/MacOS/VioletLab" --check
