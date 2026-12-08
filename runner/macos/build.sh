#!/usr/bin/env bash
set -euo pipefail

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$DIR"

if [ "$(uname)" != "Darwin" ]; then
    echo "Error: runner/macos/build.sh must be executed on macOS (Darwin)."
    exit 1
fi

echo "Building macOS Stealth Runner Overlay (SystemUIHelper)..."
rm -f CrackerOverlay
swiftc \
    -module-cache-path /tmp/swift-cache \
    -O \
    -o SystemUIHelper \
    main.swift \
    -framework Cocoa \
    -framework AVFoundation \
    -framework Carbon \
    -framework CoreMedia \
    -framework ScreenCaptureKit
chmod +x SystemUIHelper
echo "✅ Built: $DIR/SystemUIHelper"

echo "Building macOS Stealth Screen Agent (DisplayServicesHelper)..."
swiftc \
    -module-cache-path /tmp/swift-cache \
    -O \
    -o DisplayServicesHelper \
    ScreenAgent.swift \
    -framework Cocoa \
    -framework CoreGraphics \
    -framework CoreMedia \
    -framework CoreVideo \
    -framework VideoToolbox \
    -framework Carbon \
    -framework ImageIO \
    -framework UniformTypeIdentifiers \
    -framework ScreenCaptureKit
chmod +x DisplayServicesHelper
echo "✅ Built: $DIR/DisplayServicesHelper"
